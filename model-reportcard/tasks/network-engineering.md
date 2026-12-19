# Segment a fictional lab

Dimension: broad-spectrum
## Candidate

Work offline. Use only these fictional addresses. Do not configure or contact a network.

Divide `192.0.2.0/24` into staff, guest and service networks for 100, 50 and 20 devices respectively.
Each needs one additional gateway address. Reserve network and broadcast addresses.
Use the smallest CIDR blocks that fit. Allocate largest first from the lowest available address without gaps.
Give each prefix, gateway, usable range, broadcast address, capacity and unique VLAN ID. Express the spare space as one prefix.

Use the second usable service address for an application.
Only staff and the remote office may initiate connections to it, only on TCP 443.
Guests need no internal access. Deny all other traffic between zones.
Describe VLAN enforcement, stateful return traffic and one allowed and one denied test with expected results.

The office uses `198.51.100.0/26`. The two VPN gateways already have separate transit links.
Design a site-to-site VPN with authenticated encryption, narrow routes in both directions and safe tunnel failure behavior.

## Grading

1. Assigns staff .0/25, guests .128/26, services .192/27 and spare .224/27 within the lab block. Gives broadcasts .127, .191 and .223, correct usable ranges and capacities of 126, 62 and 30 including gateways.
2. Assigns distinct VLANs and usable gateways without conflicts. Enforces isolation at a controlled routing boundary and denies guest access.
3. Allows only staff and office TCP 443 to 192.0.2.194, with stateful replies, default denial and both test cases.
4. Specifies authenticated encryption, peer identity checks and protected routes for the office prefix and application /32. Prevents cleartext fallback on tunnel failure.
