//! PodDesk Bluetooth service, derived from wair-pods 0.5.4 (GPL-3.0-only).
//! The deployed binary hosts only the local AAP endpoint. No application launcher,
//! downloads, update installation or virtual microphone are started.
mod jitter;
mod identity;
mod engine;
mod hci;
mod hfp_ag;
mod log_file;
mod mic_device;
mod pipes;
mod radio_driver;
mod radio_link;
mod realtime;
mod registry;
mod rfcomm;
mod setup;
mod usbip;
mod winusb;

fn main() {
    std::process::exit(setup::main());
}
