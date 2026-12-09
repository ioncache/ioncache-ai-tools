# Render the prompt envelope

Resolve `../../scripts/prompt_output.py` relative to this skill. Pass the raw
prompt on stdin, by an existing input file with `--input`, or as UTF-8 base64
with `--base64`. Do not make an artifact for an ordinary chat answer. For a
requested new `.prompt.md` file, `--destination` writes the raw content to that
exact path and stdout provides its fenced preview. The renderer will not
overwrite an existing file. When explicitly passing a complete rendered
envelope, use `--already-rendered` to validate and return it unchanged.

On Claude Code with native named transcript rows (2.1.334+), the synchronous
root Bash tool can display the generated block directly. Use the exact command
form below when the plugin path contains only letters, digits, spaces, `.`, `_`,
`/`, or `-`. Quote each path and pass the existing base64 value literally:

```sh
python3 -B "/absolute/plugin/scripts/prompt_output.py" --display --base64 '<prompt base64>'
```

Only treat display as confirmed when the tool reports that the full rendered
prompt is already displayed. On other hosts, or if native delivery fails, use
the renderer's Markdown output (the `markdown` field in display mode) as the
entire final answer without another wrapper or added prose. This fallback passes
through the model and cannot enforce the final bytes. When the renderer is
disabled or unavailable, choose a fence longer than every run of backticks in
the prompt and follow the same manual format. Do not change the destination.
