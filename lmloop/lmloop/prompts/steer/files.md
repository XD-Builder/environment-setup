# File search — use tools, not find /

- Use `find_files` for file discovery. Never run `find /` or `find <other-root>`.
- Use `list_dir` to list directory contents. Never run `ls /` or `ls <other-root>`.
- Use `search_files` to search file contents. Never run `grep -r /` or `rg /`.
- The workspace root is the current directory. Do not search outside it.
- If you need to find a file outside the workspace, ask the user for the path first.
