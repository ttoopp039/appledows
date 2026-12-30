"""Windows Native Wi-Fi fallback for a Windows-managed WLAN interface."""
import ctypes as c
from contextlib import contextmanager
from xml.sax.saxutils import escape
import re
from dataclasses import replace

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
        rows.append(Network(name, security, min(100, item.quality), bool(profile), profile, supported,
                            connected=bool(item.flags & 1)))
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


class Profile(c.Structure):
    _fields_ = [("name", c.c_wchar * 256), ("flags", DWORD)]


class Phy(c.Structure):
    _fields_ = [("index", DWORD), ("software", DWORD), ("hardware", DWORD)]


def radio_states(api, handle, guid):
    size, data = DWORD(), c.c_void_p()
    check(api.WlanQueryInterface(handle, guid, 4, None, c.byref(size), c.byref(data), None))
    try:
        if size.value < 4:
            raise WifiError("无法读取无线开关")
        count = DWORD.from_address(data.value).value
        if not 1 <= count <= 64 or size.value < 4 + count * c.sizeof(Phy):
            raise WifiError("无线开关状态无效")
        return (Phy * count).from_buffer_copy(c.string_at(data.value + 4, count * c.sizeof(Phy)))
    finally:
        api.WlanFreeMemory(data)


MODE = re.compile(r"(<(?:[\w.-]+:)?connectionMode>)(auto|manual)(</(?:[\w.-]+:)?connectionMode>)")


def profile_xml(api, handle, guid, name):
    # No WLAN_PROFILE_GET_PLAINTEXT_KEY. The protected XML stays in this worker.
    data, flags = c.c_void_p(), DWORD()
    check(api.WlanGetProfile(handle, guid, c.c_wchar_p(name), None, c.byref(data),
                             c.byref(flags), c.byref(DWORD())))
    try:
        return c.wstring_at(data)
    finally:
        api.WlanFreeMemory(data)


def read_profiles(api, handle, guid):
    profiles = {}
    for p in entries(api, api.WlanGetProfileList, Profile, handle, guid, None):
        if not p.name or p.flags & 1:
            continue
        try:
            mode = MODE.search(profile_xml(api, handle, guid, p.name))
        except WifiError:
            continue
        if mode:
            profiles[p.name] = (mode[2] == "auto", p.flags & 2)
    return profiles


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
            self.profiles = {}
            self.power = None
            self.manage = True

    def _list(self, api, handle):
        items = entries(api, api.WlanGetAvailableNetworkList, Available, handle,
                        c.byref(self.guid), 0, None)
        current, rows = networks(items)
        return current, [replace(n, auto=self.profiles.get(n.profile)) for n in rows]

    def _profiles(self, api, handle):
        self.flags = read_profiles(api, handle, c.byref(self.guid))
        self.profiles = {name: auto for name, (auto, _) in self.flags.items()}

    def _power(self, api, handle, enabled, stop):
        guid = c.byref(self.guid)
        states = radio_states(api, handle, guid)
        if enabled is not None:
            for phy in states:
                if stop.is_set():
                    raise WifiError("已取消")
                value = Phy(phy.index, 1 if enabled else 2, 0)
                check(api.WlanSetInterface(handle, guid, 4, c.sizeof(value), c.byref(value), None))
            for _ in range(12):
                if stop.wait(.25):
                    raise WifiError("已取消")
                states = radio_states(api, handle, guid)
                if all(p.software == (1 if enabled else 2) for p in states):
                    break
        self.power = any(p.software == 1 and p.hardware == 1 for p in states)
        if enabled is not None and enabled != self.power:
            raise WifiError("无线开关未生效，请检查硬件开关和飞行模式")

    def _manage(self, api, handle, action, target, value):
        guid = c.byref(self.guid)
        old = self.flags.get(target)
        self._profiles(api, handle)
        if not old or old != self.flags.get(target):
            raise WifiError("配置已变化，请刷新后重试")
        if action == "forget":
            check(api.WlanDeleteProfile(handle, guid, c.c_wchar_p(target), None))
        else:
            xml = profile_xml(api, handle, guid, target)
            mode = "auto" if value else "manual"
            updated, count = MODE.subn(lambda m: m[1] + mode + m[3], xml)
            if count != 1:
                raise WifiError("配置不支持自动加入")
            check(api.WlanSetProfile(handle, guid, old[1], c.c_wchar_p(updated),
                                     None, True, None, c.byref(DWORD())))
        self._profiles(api, handle)
        if (action == "forget" and target in self.profiles
                or action == "auto" and self.profiles.get(target) != value):
            raise WifiError("Windows 未确认网络配置更改")

    def run(self, action, target, password, previous, stop, progress=None):
        with client() as (api, handle):
            guid = c.byref(self.guid)
            if stop.is_set():
                raise WifiError("已取消")
            if action in ("status", "power", "scan", "auto", "forget"):
                self._power(api, handle, password if action == "power" else None, stop)
                if action in ("auto", "forget"):
                    self._manage(api, handle, action, target, password)
                elif action != "scan" or not self.power:
                    self._profiles(api, handle)
                if not self.power:
                    return None, []
                if action not in ("scan", "power"):
                    return self._list(api, handle)
            if action in ("scan", "power"):
                if stop.is_set():
                    raise WifiError("已取消")
                # Read the WLAN cache immediately. Drivers may expose individual
                # BSS updates or one complete list. Never invent intermediate rows.
                if progress:
                    progress(*self._list(api, handle))
                check(api.WlanScan(handle, guid, None, None, None))
                self._profiles(api, handle)
                for _ in range(20):
                    if stop.wait(.2):
                        raise WifiError("已取消")
                    current, rows = self._list(api, handle)
                    if progress:
                        progress(current, rows)
                return current, rows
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
                    if action == "connect" and not net.saved and hasattr(api, "WlanSaveTemporaryProfile"):
                        # Save only the successfully connected temporary profile for this user.
                        if not api.WlanSaveTemporaryProfile(handle, guid, c.c_wchar_p(net.name), None, 2, False, None):
                            self._profiles(api, handle)
                            return self._list(api, handle)
                    return current, rows
            raise WifiError("Windows 未确认网络切换，请核对密码后刷新")
