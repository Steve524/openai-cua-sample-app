# Local desktop control with OpenCode

Use a local vision model to inspect and drive the primary Windows monitor. While the desktop tools are active, Windows shows a yellow screen outline, a blue pointer at the latest agent click, and an Esc hint. The indicator stays out of the model's screenshot and lets clicks and keystrokes reach your app.

## Set up on the Windows desktop you want to control

Requires Windows 10 version 2004 or later, Python 3.12+ with Tk, and OpenCode v2. OpenCode launches the desktop server in your interactive Windows session. Your model endpoint can run on the same machine or a different one.

From this checkout, install the server dependencies in a virtual environment:

~~~powershell
cd python-app/local-desktop-mcp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install 'mcp>=2.3,<3' pyautogui pynput Pillow
~~~

Merge this entry into your existing OpenCode config. Replace both paths with absolute paths from the Windows checkout.

~~~jsonc
{
  "mcp": {
    "servers": {
      "desktop": {
        "type": "local",
        "command": [
          "C:/path/to/openai-cua-sample-app/python-app/local-desktop-mcp/.venv/Scripts/python.exe",
          "C:/path/to/openai-cua-sample-app/python-app/local-desktop-mcp/server.py"
        ],
        "codemode": false,
        "timeout": { "execution": 120000 }
      }
    }
  }
}
~~~

Keep `codemode: false` so the model gets the screenshot tool directly with a PNG result. Open `/mcps` in OpenCode and wait for `desktop` to connect before prompting. You can also check the connection with `opencode mcp list` from the same project.

Use your existing local provider. The selected model and its server need **image input and structured tool calls** together. For a custom model in OpenCode v2, check that `capabilities` includes `"input": ["text", "image"]` and `"tools": true`. If you use llama-server, load the vision projector that matches the model. The capabilities setting describes what the endpoint already supports. See [OpenCode model setup](https://opencode.ai/docs/models/#compatible).

## Run a desktop task

OpenCode discovers the [desktop-control skill](../../.opencode/skills/desktop-control/SKILL.md) when started in this checkout. For use from other projects, copy its folder into your global OpenCode `skills` directory, usually `~/.config/opencode/skills`. The skill gives the model a screenshot → action → verification loop. The Windows server draws the indicators independently of the model.

For a first test, open a blank Notepad window and ask:

> Load the desktop-control skill. Click the blank Notepad document, type "Desktop control test", then verify it in a fresh screenshot and release control.

Press **Esc** while the indicator is visible to interrupt input. Desktop tools stay paused until a new session starts. When the model finishes a task, it calls the session tool to clear the indicator. If it exits without releasing, the indicator hides after 60 seconds without desktop activity.

Set `CUA_AGENT_LABEL` to change the label and `CUA_BANNER_SECONDS` to change the idle timeout.

The server captures a PNG up to 1280 pixels wide, scales click coordinates back to the primary monitor, and sends keystrokes to the focused app.
