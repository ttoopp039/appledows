// Append to a temporary copy of supervisor_mock.rs via run_wireless.py.
#[test]
fn qa061_power_off_cancels_queued_scan() {
    let (s, h, t) = setup(ServiceConfig { mode: NetMode::Concurrent, ..Default::default() }, ChipKind::Iwx);
    boot(&s, &h, t);
    h.state().ops.clear();
    s.dispatch(1, &json!({"do":"wifi-scan"}), t);
    s.dispatch(1, &json!({"do":"wifi-power","on":false}), t);
    s.tick(t);
    assert_eq!(s.snapshot()["stationEnabled"], false);
    let ops = h.state().ops.clone();
    assert!(!ops.iter().any(|op| op.starts_with("scan")), "commands after power off: {ops:?}");
}

#[test]
fn qa061_old_results_do_not_finish_a_new_scan() {
    let (s, h, t) = setup(ServiceConfig { mode: NetMode::Concurrent, ..Default::default() }, ChipKind::Iwx);
    boot(&s, &h, t);
    s.dispatch(1, &json!({"do":"wifi-scan"}), t);
    s.tick(t);
    // A's output is already buffered before B is even requested.
    h.line("event: bss 02:00:00:00:00:01 6 -74 wpa2-psk 57657374");
    h.line("event: scan-done");
    let delayed = h.output();
    s.dispatch(1, &json!({"do":"wifi-power","on":false}), t);
    s.tick(t);
    if s.snapshot()["radio"] == "starting" {
        h.line(r#"{"v":1,"event":"ready","channel":6}"#);
        s.tick(t);
    }
    s.dispatch(1, &json!({"do":"wifi-power","on":true}), t);
    s.tick(t);
    assert_eq!(s.snapshot()["scanning"], true);
    h.state().lines.extend(delayed);
    s.tick(t);
    let state = s.snapshot();
    assert_eq!(state["scanning"], true, "B has no results yet, got {:?}", state["networks"]);
    assert!(state["networks"].as_array().unwrap().is_empty());
    h.line("event: bss 02:00:00:00:00:02 6 -42 wpa2-psk 45617374");
    h.line("event: scan-done");
    s.tick(t);
    assert_eq!(s.snapshot()["networks"][0]["ssid"], "East");
    assert_eq!(s.snapshot()["scanning"], false);
}
