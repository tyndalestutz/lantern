# llm-helper

> This laptop's local air-gapped model server (systemd service, user llm, 127.0.0.1:8411).
> Custom entry.

- Check if the local model server is running:

`systemctl status llm-helper`

- Restart the local model server:

`sudo systemctl restart llm-helper`

- Show the local model server's recent logs:

`journalctl -u llm-helper -n 50 --no-pager`

- Swap which model the local server runs (reinstall with a new model file):

`sudo MODEL={{path/to/model.gguf}} bash ~/ai/airgap/install.sh`

- Show packets the airgap firewall has blocked:

`sudo nft list chain inet llm_airgap output`
