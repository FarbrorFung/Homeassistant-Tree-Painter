# Tree Painter

Paint on a spiral LED tree from any browser. Everyone who opens the page paints on the same canvas.

## Open it

- **Sidebar:** Home Assistant sidebar, Tree Painter.
- **Direct:** `http://<home-assistant-ip>:8099/` (needs the port exposed, which is the default).

## Full-page dashboard card (tablet)

1. Settings, Dashboards, Add dashboard (or use an existing one). Open it, then the pencil, then the three dots, Raw configuration editor.
2. Use a panel view with one Webpage (iframe) card:

```yaml
views:
  - title: Tree
    path: tree
    icon: mdi:pine-tree
    panel: true
    cards:
      - type: iframe
        url: http://homeassistant.local:8099/
        aspect_ratio: 100%
```

In a panel view the card should fill the whole screen. If it comes out short, raise `aspect_ratio` (for example `150%`).

Notes:

- Use the add-on's direct address on port 8099. The sidebar (ingress) address does not work inside an iframe card.
- If you open Home Assistant over **https** (Nabu Casa, a reverse proxy), the browser refuses to embed an http page. Either open Home Assistant over plain http on the home network, or put Tree Painter behind the same https proxy.
- For a tablet kiosk, hide the Home Assistant header and sidebar with the Kiosk Mode integration from HACS, or open `http://<ip>:8099/` directly and add it to the home screen.

## Options

| Option | Meaning |
| --- | --- |
| `wled_host` | IP address of the WLED controller |
| `protocol` | `ddp` (simplest) or `sacn` |
| `pixel_count`, `turns` | Strip length and starting guess for the number of turns |
| `fps` | Frames per second sent to WLED |
| `brightness` | Hard cap, 1 to 255. The Bri slider in the page works within this |
| `sacn_start_universe` | First universe when using sACN |
| `idle_release_minutes` | Stop sending after this long without painting, so WLED takes over again. 0 means never |

## Security

Port 8099 has no login. Anyone on your network who can reach it can paint on the tree. To close it, remove the port in the add-on's Network section and use the sidebar only.
