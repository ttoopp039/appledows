"""Windows Native Wi-Fi fallback for a Windows-managed WLAN interface."""
import ctypes as c
from contextlib import contextmanager
from xml.sax.saxutils import escape

from .wifi import Network, WifiError, check_password, match, valid_name

DWORD = c.c_uint32
GUID = c.c_ubyte * 16


class Interface(c.Structure):
    _fields_ = [("guid", GUID), ("description", c.c_wchar * 256), ("state", DWORD)]


class Ssid(c.Structure):
    _fields_ = [("length", DWORD), ("value", c.c_ubyte * 32)]


class Available(c.Structure):
    _fields_ = [("profile", c.c_wchar * 256), ("ssid", Ssid), ("bss", DWORD),
                ("count", DWORD), ("connectable", DWORD), ("reason", DWORD),
                ("num_types", DWORD), ("types", DWORD * 8), ("more", DWORD),
                ("quality", DWORD), ("secure", DWORD), ("auth", DWORD),
                ("cipher", DWORD), ("flags", DWORD), ("reserved", DWORD)]


class Connection(c.Structure):
    _fields_ = [("mode", DWORD), ("profile", c.c_wchar_p), ("ssid", c.c_void_p),
                ("bssid", c.c_void_p), ("bss", DWORD), ("flags", DWORD)]


def check(code):
    if code == 5:
        raise WifiError("Windows 拒绝访问，请检查「设置 → 隐私和安全性 → 位置」中的桌面应用权限")
    if code == 0x80342002:
        raise WifiError("请关闭飞行模式并打开 Windows Wi-Fi")
    if code == 1062:
        raise WifiError("Windows WLAN 自动配置服务未运行")
    if code:
        raise WifiError(f"Windows 无线操作失败（{code}），请刷新后重试")


@contextmanager
def client():
    wlan = c.WinDLL("wlanapi.dll", winmode=0x800)
    handle = c.c_void_p()
    version = DWORD()
    check(wlan.WlanOpenHandle(2, None, c.byref(version), c.byref(handle)))
    try:
        yield wlan, handle
    finally:
        wlan.WlanCloseHandle(handle, None)


def entries(wlan, function, structure, *args):
    data = c.c_void_p()
    check(function(*args, c.byref(data)))
    if not data.value:
        raise WifiError("Windows 未返回无线接口信息")
    try:
        # Both native lists start with dwNumberOfItems and dwIndex.
        count = DWORD.from_address(data.value).value
        if count > 4096:
            raise WifiError("Windows 无线列表过长，请刷新")
        return (structure * count).from_buffer_copy(c.string_at(data.value + 8, count * c.sizeof(structure)))
    finally:
        wlan.WlanFreeMemory(data)


def networks(items):
    current, rows = None, []
    for item in items:
        if item.bss != 1 or not 1 <= item.ssid.length <= 32:
            continue
        try:
            name = bytes(item.ssid.value[:item.ssid.length]).decode("utf-8")
        except UnicodeDecodeError:
            continue
        if not valid_name(name):
            continue
        profile = item.profile if item.flags & 2 else ""
        security = {7: "wpa2-psk", 9: "wpa3-sae", 6: "802.1x", 10: "owe"}.get(item.auth, "other")
        if item.auth == 1 and not item.secure:
            security = "open"
        supported = bool(item.connectable and (profile or security == "open" or
                         (security in ("wpa2-psk", "wpa3-sae") and item.cipher == 4)))
        rows.append(Network(name, security, min(100, item.quality), bool(profile), profile, supported))
        if item.flags & 1:
            current = name
    return current, rows


def temporary_profile(net, password):
    """WlanConnect consumes this in memory; neither XML nor passwords go to disk."""
    check_password(net, password)
    auth = {"open": "open", "wpa2-psk": "WPA2PSK", "wpa3-sae": "WPA3SAE"}.get(net.security)
    if not auth or (auth != "open" and not password):
        raise WifiError("此网络需要先在 Windows 中配置")
    cipher, shared = "none", ""
    if auth != "open":
        cipher = "AES"
        kind = "networkKey" if len(password) == 64 else "passPhrase"
        shared = (f"<sharedKey><keyType>{kind}</keyType><protected>false</protected>"
                  f"<keyMaterial>{escape(password)}</keyMaterial></sharedKey>")
    return ('<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f"<name>{escape(net.name)}</name><SSIDConfig><SSID><hex>{net.name.encode().hex()}</hex>"
            "</SSID></SSIDConfig><connectionType>ESS</connectionType><connectionMode>manual</connectionMode>"
            f"<MSM><security><authEncryption><authentication>{auth}</authentication>"
            f"<encryption>{cipher}</encryption><useOneX>false</useOneX></authEncryption>{shared}"
            "</security></MSM></WLANProfile>")


class Windows:
    label = "Windows WLAN"

    def __init__(self):
        with client() as (api, handle):
            adapters = entries(api, api.WlanEnumInterfaces, Interface, handle, None)
            available = [a for a in adapters if a.state in (1, 4)]
            if not available:
                raise WifiError("没有可用的 Wi-Fi 网卡，请检查无线开关或并发模式")
            chosen = min(available, key=lambda a: a.state)
            self.guid = GUID.from_buffer_copy(chosen.guid)

    def _list(self, api, handle):
        items = entries(api, api.WlanGetAvailableNetworkList, Available, handle,
                        c.byref(self.guid), 0, None)
        return networks(items)

    def run(self, action, target, password, previous, stop):
        with client() as (api, handle):
            guid = c.byref(self.guid)
            if action == "scan":
                if stop.is_set():
                    raise WifiError("已取消")
                check(api.WlanScan(handle, guid, None, None, None))
                if stop.wait(4):
                    raise WifiError("已取消")
                return self._list(api, handle)
            current, rows = self._list(api, handle)
            if current != previous or stop.is_set():
                raise WifiError("当前连接已变化，请刷新")
            if action == "disconnect" and current:
                check(api.WlanDisconnect(handle, guid, None))
            elif action == "connect":
                net = match(rows, target)
                check_password(net, password)
                saved = bool(net.profile and not password)
                profile = net.profile if saved else temporary_profile(net, password)
                params = Connection(0 if saved else 1, profile, None, None, 1, 0)
                check(api.WlanConnect(handle, guid, c.byref(params), None))
                del params, profile, password
            else:
                raise WifiError("请刷新后重试")
            for _ in range(40):
                if stop.wait(.5):
                    raise WifiError("已取消")
                current, rows = self._list(api, handle)
                if action == "connect" and current == target.name or action == "disconnect" and not current:
                    return current, rows
            raise WifiError("Windows 未确认网络切换，请核对密码后刷新")
