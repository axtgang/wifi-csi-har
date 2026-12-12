"""Send bounded, paced UDP traffic to your own local hotspot; not a CSI simulator."""
import argparse
import ipaddress
import socket
import struct
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, help='Laptop Wi-Fi IPv4 address')
    parser.add_argument('--target', required=True, help='Your own hotspot IPv4 gateway')
    parser.add_argument('--seconds', type=int, default=90)
    args = parser.parse_args()
    source = ipaddress.IPv4Address(args.source)
    target = ipaddress.IPv4Address(args.target)
    if not (source.is_private and target.is_private) or any(
            a.is_loopback or a.is_multicast or a.is_unspecified for a in (source, target)):
        parser.error('Use the private IPv4 addresses of your Wi-Fi adapter and own hotspot.')
    subnet = ipaddress.IPv4Network(str(source) + '/24', strict=False)
    if target not in subnet or target in (source, subnet.network_address, subnet.broadcast_address):
        parser.error('This pilot helper requires distinct source/target in the same /24 subnet.')
    if not 1 <= args.seconds <= 120:
        parser.error('Duration must be 1-120 seconds.')
    # No receiving service is required: the Pi observes the outgoing Wi-Fi frames.
    # Port 5501 is deliberately distinct from Nexmon CSI UDP port 5500.
    sent = skipped = 0
    period = 0.01
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((str(source), 0))
        start = due = time.perf_counter()
        end = start + args.seconds
        print('Sending to your local hotspot at a target 100 datagrams/s.', flush=True)
        print('Switch to the Pi terminal and start the 20-second capture now.', flush=True)
        try:
            while time.perf_counter() < end:
                now = time.perf_counter()
                if now < due:
                    time.sleep(due - now)
                now = time.perf_counter()
                if now >= end:
                    break
                missed = max(0, int((now - due) / period))
                skipped += missed
                payload = b'CSI-PILOT' + struct.pack('!Id', sent, now - start)
                sock.sendto(payload.ljust(1000, b'\x00'), (str(target), 5501))
                sent += 1
                due += (missed + 1) * period
        except KeyboardInterrupt:
            print('\nStopped by user.')
        elapsed = time.perf_counter() - start
    print('Finished: sent=%d, skipped scheduling slots=%d, elapsed=%.2fs, mean=%.2f/s' %
          (sent, skipped, elapsed, sent / elapsed))
    print('These are laptop send counts, not measured CSI reception or radio frame counts.')


if __name__ == '__main__':
    main()
