# Lab systemd units

Per-user systemd units that deploy the lab's read-only bodies as recurring
jobs. Drop into `~/.config/systemd/user/`, then `systemctl --user
daemon-reload && systemctl --user enable --now lab-steward.timer`.

## lab-steward (EXP-024)

Fires `scripts/lab-steward-brief.sh` daily at 07:55 local. The script calls
`lab steward report --push-sticky`, which:

- runs the EXP-024 steward body (read-only),
- prints a markdown morning brief to stdout (captured to the systemd journal),
- pushes the same markdown into the `sticky` floating-note window.

Read-only by construction: the body registers no write or irreversible tools.

To install:

```bash
cp /data/lab/code/scripts/systemd/lab-steward.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now lab-steward.timer
```

To preview tomorrow's first fire time:

```bash
systemctl --user list-timers lab-steward.timer
```

To run on-demand without waiting for the timer:

```bash
systemctl --user start lab-steward.service
journalctl --user-unit lab-steward.service -n 200
```

Or run the body directly: `lab steward report --push-sticky`.
