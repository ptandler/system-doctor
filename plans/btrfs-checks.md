- check if [btrfs-headroom](https://github.com/Mr-Tao/btrfs-headroom) is installed and ggf. tell how to install (if btrfs fs is used somewhere), check if its service is enabled and running 
    - suggest to run btrfs balance (with increasing order)
- check if there is an schedules balance

other things that perplexity recommended:

systemctl --failed --no-legend
journalctl -p 3 -b --no-pager
btrfs device stats /
btrfs scrub status /
