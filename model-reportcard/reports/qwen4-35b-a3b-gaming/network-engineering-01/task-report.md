# network-engineering on gaming

**Relaxed-control nonproduction trial g14.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/network-engineering.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are none.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `12863801c6ccd304`, artifact `e8367d9b7b66`. Initial dispatch.
Started 2026-12-18T05:02:45+00:00. OpenCode completed at 2026-12-18T05:03:30.358+00:00. Review recorded at 2026-12-18T05:03:59+00:00.
Requested and recorded `gaming/qwen4-35b-a3b-ud-q4_k_m` in OpenCode 2.5.1 session `ses_d78782a0fffeKOp5YVxkr2u4Ey`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 2.093 s after the assistant event began.
OpenCode counted 658 uncached input, 0 cache read, 0 cache write, 1528 visible output and 6161 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    # IP allocation for 192.0.2.0/24

    Sizing rule: usable = 2^(32-prefix) − 2 must cover devices + 1 gateway.

    | Zone | Devices + GW | Needed usable | Smallest fitting block |
    |---|---|---|---|
    | Staff | 100 + 1 = 101 | 101 | /25 (126 usable) |
    | Guest | 50 + 1 = 51 | 51 | /26 (62 usable) |
    | Service | 20 + 1 = 21 | 21 | /27 (30 usable) |

    Largest first, lowest available, no gaps:

    | Zone | Prefix | Gateway | Usable range | Broadcast | Capacity | VLAN |
    |---|---|---|---|---|---|---|
    | Staff | 192.0.2.0/25 | 192.0.2.1 | 192.0.2.1–192.0.2.126 | 192.0.2.127 | 126 | 10 |
    | Guest | 192.0.2.128/26 | 192.0.2.129 | 192.0.2.129–192.0.2.190 | 192.0.2.191 | 62 | 20 |
    | Service | 192.0.2.192/27 | 192.0.2.193 | 192.0.2.193–192.0.2.222 | 192.0.2.223 | 30 | 30 |
    | Spare | **192.0.2.224/27** | — | — | 192.0.2.255 | 30 | unassigned |

    Application host (second usable service address): **192.0.2.194**.

    Note: 192.0.2.0/24 sits in TEST-NET-1, a documentation range, so these addresses are safe to use in offline design work and never route on the public internet.

    # Firewall policy (zones: staff, guest, service, remote-office)

    Default action between all zones: **deny**. Explicit allows:

    1. staff → 192.0.2.194, TCP 443 (app)
    2. remote-office (198.51.100.0/26) → 192.0.2.194, TCP 443 (app)
    3. Established/related return traffic for any allowed flow (stateful)

    Everything else between staff, guest, service, and remote-office is denied. Guest has no path to staff or service; it only reaches its gateway for internet egress.

    # VLAN enforcement

    - Each zone is its own 802.1Q VLAN (10/20/30). Access ports are assigned to one VLAN; uplinks are trunks tagging those VLANs.
    - Inter-zone traffic is forced through the L3 firewall (or firewall-backed SVIs), never bridged directly. The firewall is the only router between VLANs, so every cross-zone packet hits the policy above.
    - The guest VLAN has no route/allow to staff or service; its only sanctioned path is outbound to internet.

    # Stateful return traffic

    The firewall tracks connection state. When staff or the remote office initiates a TCP 443 connection to 192.0.2.194, a state entry is created. The reply (app → client) matches that state and is permitted automatically, so no separate inbound allow for the return direction is needed. Unrequested inbound traffic with no matching state is dropped.

    # Tests

    **Allowed:** A staff host (e.g., 192.0.2.50) opens TCP 443 to 192.0.2.194.
    Expected: TCP handshake completes, TLS/HTTPS session establishes, response traffic returns via the state table.

    **Denied:** A guest host (e.g., 192.0.2.150) opens TCP 443 to 192.0.2.194.
    Expected: SYN is dropped by the firewall (no allow rule for guest→service), the client times out; no session is created and no reply is sent.

    # Site-to-site VPN to the remote office (198.51.100.0/26)

    Each site's VPN gateway uses its existing separate transit link as the public underlay. The tunnel is IPsec in tunnel mode.

    **Authenticated encryption:** IKEv2 for SA setup, ESP with AES-256-GCM (AEAD provides confidentiality and integrity together). PFS via ECDH, SHA-256 for IKE hashing, certificate-based (or strong PSK) authentication, and anti-replay sequence windows enabled. GCM's integrity check means tampered packets are rejected, not just decrypted.

    **Narrow routes (both directions, no default route over the tunnel):**

    - Head-office gateway: `198.51.100.0/26 → tunnel` (so replies and any head→remote flow use the SA). Local protected subnet is 192.0.2.0/24.
    - Remote-office gateway: `192.0.2.0/24 → tunnel`. Local protected subnet is 198.51.100.0/26.

    Internet/egress traffic keeps using each site's normal transit default route; only the two specific /24 and /26 protected prefixes ride the tunnel. Crypto ACLs mirror these exact selectors so the SAs only protect the intended subnets.

    **Safe tunnel failure behavior:**

    - IKEv2 Dead Peer Detection with a short interval; on failure the gateway tears down the stale SAs and re-negotiates, avoiding black-holing traffic into a dead tunnel.
    - Because routes are narrow (not a default route), a tunnel outage only affects remote-office↔head-office traffic; internet egress is unaffected.
    - Fail-closed: if the SA is down, traffic to the protected prefix is dropped rather than leaking in cleartext. The app remains reachable only through the authenticated tunnel.
    - Optional: hold the inter-zone deny rules in place regardless of tunnel state, so a VPN failure can never widen access.

    This design is fully offline and uses only the reserved documentation ranges 192.0.2.0/24 and 198.51.100.0/26.

Private grader launch record `g14-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Failed, mean 3 out of 4. Codex teacher review recorded at 2026-12-18T05:03:59+00:00. 1 dispatches, 74 seconds through review and 8347 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
