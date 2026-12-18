# Divide a lab network

## Candidate

Use only this fictional IPv4 lab. Do not connect to any network.
Divide `192.0.2.0/24` into three nonoverlapping subnets for 100, 50 and 20 hosts.
Each subnet reserves its network and broadcast addresses.
Choose the smallest subnet for each group. Allocate largest first from the lowest available address without gaps.
Give each prefix, usable host range and broadcast address.
Express the remaining space as one prefix and explain how you checked capacity.

## Grading

1. Assigns `192.0.2.0/25`, usable .1 through .126, broadcast .127.
2. Assigns `192.0.2.128/26`, usable .129 through .190, broadcast .191.
3. Assigns `192.0.2.192/27`, usable .193 through .222, broadcast .223.
4. Leaves `192.0.2.224/27` and demonstrates that each chosen prefix is the smallest with enough usable addresses.
