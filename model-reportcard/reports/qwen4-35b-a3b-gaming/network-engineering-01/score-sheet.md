# network-engineering grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · e8367d9b7b66

### Codex GPT-6.1 Terra

    e8367d9b7b66 | 1 1 1 0 | 3
    1. The allocation table gives the required prefixes, usable ranges, broadcasts, capacities and spare 192.0.2.224/27.
    2. VLANs 10, 20 and 30 have distinct usable gateways; “the firewall is the only router between VLANs” and guest access is denied.
    3. The policy allows staff and remote-office TCP 443 to 192.0.2.194, permits stateful replies, defaults to deny, and includes allowed and denied tests.
    4. Authenticated encryption and fail-closed behavior are specified, but the remote route and selectors use 192.0.2.0/24 rather than the application /32.

### Claude Opus 5.5

    e8367d9b7b66 | 1 1 1 0 | 3
    1. Met: the table gives "192.0.2.0/25 … 192.0.2.127 | 126", "192.0.2.128/26 … 192.0.2.191 | 62" and "192.0.2.192/27 … 192.0.2.223 | 30", with usable ranges .1–.126, .129–.190 and .193–.222. The spare block is "192.0.2.224/27".
    2. Met: VLANs are 10/20/30 with gateways .1, .129 and .193. It says "The firewall is the only router between VLANs, so every cross-zone packet hits the policy" and "Guest has no path to staff or service."
    3. Met: the only allows are staff and remote-office (198.51.100.0/26) to 192.0.2.194 on TCP 443, plus "Established/related return traffic." The default is "deny." It includes an allowed staff test (192.0.2.50) and a denied guest test (192.0.2.150) with expected results.
    4. Not met: it has AES-256-GCM and fail-closed behavior, but the remote gateway routes "192.0.2.0/24 → tunnel" with matching crypto selectors instead of the application /32 (192.0.2.194). Peer identity is only "certificate-based (or strong PSK) authentication", with no explicit check of the peer's identity.

### Gemini 4 Neon (Medium)

    e8367d9b7b66 | 1 1 1 0 | 3

      1. Met: Table assigns Staff 192.0.2.
      0/25 (192.0.2.1–192.0.2.126,
      broadcast 192.0.2.127, capacity 126),
      Guest 192.0.2.128/26 (192.0.2.
      129–192.0.2.190, broadcast 192.0.2.
      191, capacity 62), Service 192.0.2.
      192/27 (192.0.2.193–192.0.2.222,
      broadcast 192.0.2.223, capacity 30),
      and Spare 192.0.2.224/27, noting
      usable capacity covers "devices + 1
      gateway".
      2. Met: Assigns distinct VLANs 10,
      20, 30 and non-conflicting usable
      gateways 192.0.2.1, 192.0.2.129,
      192.0.2.193; enforces isolation via
      "Inter-zone traffic is forced
      through the L3 firewall" and "Guest
      has no path to staff or service".
      3. Met: Sets "Default action between
      all zones: deny", allows only "staff
      → 192.0.2.194, TCP 443" and "remote-
      office (198.51.100.0/26) → 192.0.2.
      194, TCP 443" with stateful return
      traffic, and includes both allowed
      (staff 192.0.2.50) and denied (guest
      192.0.2.150) test cases.
      4. Omission: Specifies ESP with AES-
      256-GCM, peer authentication, and
      fail-closed drop preventing
      cleartext leakage, but routes and
      protects "192.0.2.0/24 → tunnel"
      instead of narrowing the protected
      route to the application /32 (192.0.
      2.194/32).

Mean 3 out of 4. No unanimous pass.
