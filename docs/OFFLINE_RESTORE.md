# Protect a portable Exchange review before upgrading

Use a local, encrypted drive you control. The backup itself is unencrypted.
Keep it outside the extracted application, version control and shared folders.
Never upload it for support. Keep your original data and previous app intact.

1. Halt and close Exchange. Wait for any workers and the app window to exit.
   Open `Recovery Exchange.cmd` beside `Start Exchange.cmd`.
2. Choose **1**. Confirm the source folder. Enter a new absolute folder
   such as `D:\Private\BeforeUpgrade` on a trusted drive with an existing
   parent. Type `CLOSED` only if the app is closed. Save the printed
   SHA-256 separately in a trusted location.
3. Reopen the tool. Choose **2** and give the backup folder and saved
   SHA-256. A mismatch means stop and check the original selection.
4. Choose **3** to restore into a different new folder. The tool also
   verifies the copy. Use **4** to repeat that check before opening
   the restored copy. Opening the app can legitimately change its files.

To test the new version, extract a separate copy. Create its empty
`Review data` **parent** folder, then choose the following new restore
destination inside that copy before its first launch.

```text
Review data\NexusExchange
```

The launcher never replaces your existing installation, starts the
application, or resumes a task. If a check stops, keep the originals and
avoid using any partial folder. Review storage health and remaining space.
To roll back a rehearsal, close the test copy and return to the untouched
previous installation. Do not merge divergent histories automatically.

## Scope and limits

Exchange copies recognized databases from `Review data/NexusExchange` and
the latest Scout report if present. Preserve your original evidence,
exports, credentials and other files separately. They are outside this
backup. The application must close cleanly and release its runtime lock.
Keep `REVISIONS.txt` beside the launcher. It supplies the v2 build label.

The SHA-256 identifies the canonical manifest payload. Both backup formats
check historical Scout observations, available search receipts, preferences
and saved checklists, including older editions. An older profile revision
is allowed. A checklist must still refer to its exact observation. Legacy
searches without individual references cannot establish those links.
Check the restored journal for interrupted tasks. Startup remains halted.

See [database maintenance](DATABASE_BACKUP.md) for the source CLI, size
limits, exclusions and distinctions between the two backup formats.

Use trusted, stable local folders. The checks cannot prevent a malicious
filesystem writer, guarantee survival of a power cut, authenticate a
publisher or authorize any external action. In a command window, run
`"Recovery Exchange.cmd" --check` for a disposable rehearsal with invented
data. Owner-machine upgrade and rollback review are still required.
