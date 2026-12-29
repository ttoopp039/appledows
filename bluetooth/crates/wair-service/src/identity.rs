//! Adapter identity only. No network or executable update handling.
use std::{io::{self, Read}, ptr};
use windows_sys::Win32::Security::Cryptography::{
    BCRYPT_HASH_HANDLE, BCRYPT_SHA256_ALG_HANDLE, BCryptCreateHash, BCryptDestroyHash, BCryptFinishHash, BCryptHashData,
};
// SHA-256 (BCrypt)

struct Hash(BCRYPT_HASH_HANDLE);

impl Drop for Hash {
    fn drop(&mut self) {
        // SAFETY: the handle is owned.
        unsafe { BCryptDestroyHash(self.0) };
    }
}

fn nt(status: i32) -> io::Result<()> {
    if status < 0 { Err(io::Error::other(format!("BCrypt error 0x{status:08X}"))) } else { Ok(()) }
}

/// The SHA-256 of everything `reader` yields.
pub fn sha256(mut reader: impl Read) -> io::Result<[u8; 32]> {
    let mut h = Hash(ptr::null_mut());
    // SAFETY: the pseudo-handle needs no provider; BCrypt allocates the hash object.
    nt(unsafe { BCryptCreateHash(BCRYPT_SHA256_ALG_HANDLE, &mut h.0, ptr::null_mut(), 0, ptr::null(), 0, 0) })?;
    let mut buf = vec![0u8; 64 * 1024];
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            break;
        }
        // SAFETY: `n` bytes of the buffer are valid.
        nt(unsafe { BCryptHashData(h.0, buf.as_ptr(), n as u32, 0) })?;
    }
    let mut out = [0u8; 32];
    // SAFETY: SHA-256 output is 32 bytes.
    nt(unsafe { BCryptFinishHash(h.0, out.as_mut_ptr(), 32, 0) })?;
    Ok(out)
}

