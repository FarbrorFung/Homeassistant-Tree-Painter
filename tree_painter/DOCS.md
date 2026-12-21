# Tree Painter

Paint on a spiral LED tree from any browser. Everyone who opens the page paints on the same canvas.

## Open it

- **Sidebar:** Home Assistant sidebar, Tree Painter.
- **Direct:** `http://<home-assistant-ip>:8099/` (needs the port exposed, which is the default).

## Full-page dashboard card (tablet)

1. Open the dashboard, pencil, three dots, Raw configuration editor.
2. Use a panel view with one Webpage (iframe) card.

**Away from home, or whenever Home Assistant is on https**, use the add-on's ingress address. It is on the same address as Home Assistant, so the browser accepts it. Open Tree Painter from the sidebar once, copy the path from the address bar (it looks like `/api/hassio_ingress/<long-token>/`), and use that:

```yaml
views:
  - title: Tree
    path: tree
    icon: mdi:pine-tree
    panel: true
    cards:
      - type: iframe
        url: /api/hassio_ingress/<long-token>/
        aspect_ratio: 100%
```

**At home on plain http**, the direct address also works: `url: http://homeassistant.local:8099/`.

In a panel view the card should fill the whole screen. If it comes out short, raise `aspect_ratio` (for example `150%`).

Notes:

- Ingress sessions expire after a while. If the card ever goes blank or shows an error after the tablet has slept, open Tree Painter from the sidebar once and reload the dashboard.
- The direct address on port 8099 is not refused by the browser only when Home Assistant itself is on http. On https the browser blocks it.
- For a tablet kiosk, hide the Home Assistant header and sidebar with the Kiosk Mode integration from HACS, or open the page directly and add it to the home screen.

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
