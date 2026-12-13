# Enroll each Telegram account separately

1. On a new deployment, map the intended groups and owner using the installer bindings first. Both workers start masked. Set the two distinct expected account IDs in the private enrollment configuration. The owner ID is not a substitute for the ID of the account speaking as Nikita.
2. In a private root terminal, run `/usr/local/sbin/nikita-telegram-enroll --status`. For a new account use the same command with `nikita` or `dim` in place of `--status`. Enter your own application details and authorize using the matching account. Never expose the QR, code, session or second factor. Do not copy a running session.
3. Check identity, reply modes, tools and permissions before unmasking and starting the corresponding worker: `tg-agent.service` or `pi-telegram@dim.service`. Never start a second Nikita worker. An enrolled account does not prove message delivery.
4. Check the selected profile, addressing mode and permissions before investigating a missing reply. Voice or video selection never overrides admission. Do not send test messages without permission. A private Backup can include sessions and conversations; do not share it.
