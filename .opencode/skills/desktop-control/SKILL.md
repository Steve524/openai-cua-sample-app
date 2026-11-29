---
name: desktop-control
description: Use the desktop MCP tools to see and interact with Windows apps when the user asks to operate their desktop, click through a UI, or verify a visible result.
---

1. Call the desktop session tool with action `start` when the user asks you to take control. Take a screenshot before choosing a target.
2. Read click coordinates from the latest screenshot in pixels from the top-left corner. Click a field before typing. Make one input call at a time, then take a fresh screenshot to see what happened. Wait and observe again if the app is loading. Use Page Down or a visible scrollbar to reach content below the fold.
3. If a screenshot arrives as text only or the target is unclear, release the session and explain what you need to see. If any tool says CANCELLED, stop desktop calls and wait for the user to ask you to resume.
4. Verify the requested result in a final screenshot, then finish the session with action `finish`. Report what you observed.
