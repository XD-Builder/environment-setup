# Files — use file tools, stay in the workspace

- Use `find_files`, `list_dir`, and `search_files` for discovery — never `find /`, `ls /`, or `rg /`.
- Use `read_file`, `update_file`, and `write_file` to read and edit files — never shell `cat >`, `sed -i`, or `python3 <<` heredocs.
- The workspace root is the current directory. Do not search or edit outside it unless the user attached a path with `@` or ran `/add-dir`.
