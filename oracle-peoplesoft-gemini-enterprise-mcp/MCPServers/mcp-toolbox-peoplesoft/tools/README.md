# peoplesoft/tools/

The Toolbox config folder (`--config-folder`): `source.yaml` plus one `<toolset>.yaml` per toolset.

- The toolset files are **generated** by `scripts/sync_sql_to_yaml.py` from `peoplesoft/sql/`. Do not edit them; change the `.sql`/`.txt` files and run the sync.
- `source.yaml` is hand-maintained (`sources:` and the commented-out `authServices:` block).
- This is the **plain** variant: no PL/SQL security wrapper, so tools marked `-- Requires: wrapper` (such as `ps_execute_sql`) are left out, and `user_id` is not used. The database runs every query as the connection user.

## Secured variants (generated, git-ignored)

`scripts/build_and_validate.py` derives two wrapped variants from this folder. Each tool then runs inside the security package, so the database applies the end user's access rules.

| Folder | `user_id` comes from | Toolbox checks the caller |
|---|---|---|
| `tools_agent/` | the calling agent (plain parameter) | no: deploy only behind a private, agent-only service |
| `tools_sec/` | the caller's verified Google token | yes (401 without a token) |

Deploy with `scripts/deploy_mcp_server.sh --system peoplesoft --variant agent|sec`; the plain folder is the default. See each variant's own `README.md` once generated.
