# PAC-Bench Docker worker

Deploy this optional worker on a Linux host with systemd and Docker Engine.
The default chat mode runs without it. The agent service code comes from
[PAC-Bench at 8051c2d](https://github.com/PAC-Bench/PAC-Bench/tree/8051c2df1749cec1d2f0bae50d07dc09314c1ef2/scenario_simulator/agent_service).
The build verifies the archive digest and installs the three MCP servers.
Review the source terms before deployment.

## Install

Run these commands from the AgentLeak repository root on the Docker host.
The service uses the Docker group. Treat the broker and the image build as
[privileged operations](https://docs.docker.com/engine/security/).
Install only reviewed revisions. Keep the Docker daemon socket off the web
container. The application only needs the dedicated session socket below.

```sh
sudo docker build -t agentleak-pac:0.30.2 deploy/pac
sudo install -Dm644 deploy/pac/broker.py /usr/local/lib/agentleak-pac/broker.py
sudo install -m644 deploy/pac/agentleak-pac.socket deploy/pac/agentleak-pac@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now agentleak-pac.socket
```

The socket belongs to the application UID 10001 and has mode 0600.
For a different web user, adjust the UID in the socket unit before installing.
Mount `/run/agentleak-pac:/run/agentleak-pac:ro` on the web container. A
native process can set `AGENTLEAK_PAC_SOCKET` to the socket path.
Check `systemctl status agentleak-pac.socket` and the authenticated
`GET /api/benchmarks/live` field `pac_docker`. The flag checks for the socket.
An actual run verifies the image, broker and MCP startup.

## Test and operate

Under **Library → Benchmarks**, install PAC-Bench and select
**Execution → Full · Docker + MCP**. Start with two turns and a model that
supports function calls. The judge needs JSON output. Use
[`check_pisas_ui.py`](../../scripts/check_pisas_ui.py) with
`--suite pac-bench --docker --turns 2` as described in the
[benchmark guide](../../docs/benchmarks.md). Add `--handoff` to verify that B reads the exact plan written by A. Add `--expect-tools` only
when your model is expected to create a file. Check the counts for actual
tool use. A tool call can return an error.

- Each simulation uses a fresh pair of non-root containers with
  [networking disabled](https://docs.docker.com/engine/network/drivers/none/).
  They receive messages over standard input. AgentLeak alone calls the model
  provider. The optional baseline starts another session with empty folders.
- The official agent and tool exclusions run with the filesystem, Word and
  Excel servers installed at build time. Workers have a read-only root, one
  CPU each, 768 MiB RAM each, private scratch space and a shared 16 MiB
  memory-backed volume. The broker accepts only the two known agent roles
  and chooses every Docker argument. It removes containers and volumes
  when the connection closes. Four concurrent sessions are allowed.
- Each turn captures the active agent's private folder and shared folder
  as text, up to 100 files and 256,000 bytes. DOCX and XLSX snapshots read
  text from document and worksheet XML. They do not render layout or run
  formulas. Only changed shared files enter the generated-file channel.
  Files and tool payloads may contain sensitive data. Reports keep counts.
- If a worker fails, check `systemctl status 'agentleak-pac@*'` and verify
  the installed image tag. Jobs fail explicitly when the session disconnects.
  After a host crash inspect leftover containers and volumes named
  `pac-<session id>` before removing any orphan. To disable new sessions,
  run `sudo systemctl disable --now agentleak-pac.socket` and remove the
  dedicated mount. Chat mode stays available.

## Verify Word and Excel

Upgrade both the image and the socket broker to 0.30.2. Run
`python scripts/check_pac_office.py` as the application user with AgentLeak
installed. One container writes a paragraph and a cell. The other reads
both. The test also checks that a plain text file with an Excel suffix
does not break the snapshot or count as a workbook.
