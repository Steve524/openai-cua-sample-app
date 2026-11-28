# Local desktop MCP server (four named tools, no API key)

A drop-in alternative to the `exec_py` approach in [`../app/responses_loop.py`](../app/responses_loop.py),
built while adapting this sample's screenshot → action → screenshot loop to a **local** model served by
`llama-server` and driven by OpenCode instead of the Responses API.

Nothing in `python-app/app/` is modified. This directory is self-contained: two files, stdlib + `pyautogui`
+ `mcp` + `pynput`, no `OPENAI_API_KEY`.

## What changed, and why

| Upstream | Here | Why |
|---|---|---|
| One `exec_py` tool: the model writes arbitrary Python | Four named tools: `screenshot`, `click`, `type_text`, `press_key` | A local 35B model writes worse Python than a frontier model. Named tools with validated arguments fail as a clear error message instead of a stack trace, and the model cannot read files or reach the network by accident. |
| Responses API, `OPENAI_API_KEY`, `previous_response_id` | Any OpenAI-compatible base URL (`http://127.0.0.1:8090/v1`) | The loop runs on the client side, so a local server needs no server-side conversation state. |
| `log()` text + `display()` images returned as `function_call_output` | Screenshot returned as an MCP tool result with MIME `image/png` | Same image, different transport. Requires the client's MCP server entry to be non-Code-Mode, or the image is serialized into text instead of forwarded natively. |
| Full-resolution `pyautogui.screenshot()` | Downscaled to 1280 wide, 256-colour palette | 563 KB → 190 KB per shot on a 2560x1440 desktop. Cheaper in tokens and latency; UI text stays legible. |
| Failsafe corner ends the run | Visible banner + global **Esc** | A corner is easy to hit by accident and impossible to explain to a model that is about to click there. The banner names the agent and states the escape hatch. |
| Held-input release on stop | Same idea: every tool checks the cancel flag before acting | `type_text` checks every 80 characters, so a long paste stops mid-way instead of finishing. |

## The two details that took the longest

- **One coordinate system.** The model reads a point off the screenshot it was given, so `click` accepts
  *image* coordinates and maps them to the physical screen. The model never needs to know the display is
  2560x1440. `SetProcessDpiAwarenessContext(-4)` must run before `pyautogui` is imported, or PIL's grab and
  the mouse disagree whenever display scaling is not 100%.
- **The banner must not appear in screenshots.** It is a topmost Tk window with
  `WDA_EXCLUDEFROMCAPTURE`, so it is visible to the human and invisible to the model. Without that the model
  reads its own banner and starts reasoning about it. It also never takes focus, or typed text would land in
  the banner instead of the target window.

## Run it

```powershell
python server.py          # speaks MCP over stdin/stdout
```

Client config (OpenCode shown; T3 Code inherits it):

```jsonc
{
  "mcp": {
    "servers": {
      "desktop": {
        "type": "local",
        "command": ["python", "<path>\\local-desktop-mcp\\server.py"],
        "codemode": false,
        "timeout": { "startup": 60000, "execution": 120000 }
      }
    }
  }
}
```

`codemode: false` is load-bearing: it is what makes the screenshot arrive as a native tool-result image.

Environment: `CUA_AGENT_LABEL` (name shown in the banner, default `OpenCode`), `CUA_BANNER_SECONDS`
(auto-hide delay, default 10).

## Verified on

`Qwen3.6-35B-A3B` at Q4 through `llama-server` build `b12627`, and `Qwen3.5-9B` via Ollama:

- read a 4-character code from an image that was never in the prompt, then emitted a real structured tool
  call and used the returned value in the next turn;
- through OpenCode: screenshot → `click` → `type_text` → screenshot typed a phrase into a blank Notepad and
  read it back from a fresh capture;
- banner present while tools run, absent from the captured PNG (0 banner pixels), Esc refuses the next
  action with the cursor unmoved, and the agent's own `press_key("esc")` is not treated as a cancel.

The canonical copy of these two files lives with the rest of that setup's notes; this fork is the public
record of where the design came from.
