// CEID desktop widget: a frosted card on the desktop layer (above the wallpaper, below windows).
// Data: local CEID dashboard server (http://127.0.0.1:47815/api/widget).
//   left click  -> open the dashboard          drag        -> move (position is saved)
//   right click -> settings row (visibility mode, size, reset position, hide)
// Settings live in ~/.local/state/ceid-widget.json. CLI: ceid-dashboard --widget show|hide|toggle|reset|always|empty
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import QtQuick
import QtQuick.Shapes
import qs.Commons

Item {
  id: root

  readonly property string home: Quickshell.env("HOME")
  readonly property string api: "http://127.0.0.1:47815/api/widget"
  readonly property string font: "SF Pro Display"
  readonly property int baseW: 336
  property var info: null
  property bool online: false
  property real nowTs: Date.now() / 1000
  property bool settingsOpen: false

  readonly property bool darkTheme: (Color.background.r * 0.299 + Color.background.g * 0.587 + Color.background.b * 0.114) < 0.5
  readonly property color fg: Color.foreground
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.58)
  readonly property color faint: Qt.rgba(fg.r, fg.g, fg.b, 0.10)
  readonly property color red: darkTheme ? "#FF453A" : "#FF3B30"
  readonly property color orange: darkTheme ? "#FF9F0A" : "#FF9500"
  readonly property color green: darkTheme ? "#30D158" : "#34C759"
  readonly property var months: ["Ιαν", "Φεβ", "Μαρ", "Απρ", "Μαΐ", "Ιουν", "Ιουλ", "Αυγ", "Σεπ", "Οκτ", "Νοε", "Δεκ"]

  // ---------------------------------------------------------------- persisted settings
  FileView {
    id: store
    path: root.home + "/.local/state/ceid-widget.json"
    watchChanges: true
    onFileChanged: reload()
    onLoadFailed: writeAdapter()          // first run: create the file with defaults
    JsonAdapter {
      id: cfg
      property real x: -1                 // -1 = default (top right)
      property real y: -1
      property bool hidden: false
      property string mode: "empty"       // "empty": only on empty workspaces, "always": always on the desktop layer
      property real size: 1.0
    }
  }
  function save() { store.writeAdapter() }

  // ---------------------------------------------------------------- data
  function cc(o) { return o ? (darkTheme ? o.dark : o.light) : Color.accent }
  function fmt(v) { return v === null || v === undefined ? "—" : String(Math.round(v * 100) / 100).replace(".", ",") }
  function until(ts) {
    var s = ts - nowTs
    if (s <= 0) return "τώρα"
    var m = Math.ceil(s / 60)
    if (m < 60) return "σε " + m + "′"
    var h = Math.floor(m / 60)
    if (h < 24) return "σε " + h + " ώ" + (m % 60 ? " " + (m % 60) + "′" : "")
    return "σε " + Math.round(h / 24) + " ημ."
  }
  function dayDiff(dateStr) {
    var p = dateStr.split("-"), d = new Date(+p[0], +p[1] - 1, +p[2]), t = new Date()
    t.setHours(0, 0, 0, 0)
    return Math.round((d - t) / 86400000)
  }
  function dlLabel(x) {
    var n = dayDiff(x.date)
    return n <= 0 ? (x.timed ? until(x.ts) : "σήμερα") : n === 1 ? "αύριο" : "σε " + n + " ημ."
  }
  function refresh() { if (!fetcher.running) fetcher.running = true }

  Process {
    id: fetcher
    command: ["curl", "-sf", "-m", "8", root.api]
    stdout: StdioCollector {
      onStreamFinished: {
        try { root.info = JSON.parse(text); root.online = true } catch (e) { root.online = false }
      }
    }
    onExited: function(code) {
      if (code !== 0) {
        root.online = false
        if (!starter.running) starter.running = true      // dashboard server not running yet: start it
      }
    }
  }
  Process {
    id: starter
    command: [root.home + "/.local/bin/ceid-dashboard", "--server-only"]
    onExited: retry.restart()
  }
  Timer { id: retry; interval: 2500; onTriggered: root.refresh() }
  Timer { interval: 60000; running: true; repeat: true; triggeredOnStart: true; onTriggered: root.refresh() }
  Timer { interval: 1000; running: true; repeat: true; onTriggered: root.nowTs = Date.now() / 1000 }

  // keep Hyprland's per-workspace window lists current (they start empty until refreshed)
  Component.onCompleted: Hyprland.refreshToplevels()
  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (["openwindow", "closewindow", "movewindow", "movewindowv2", "workspace", "workspacev2", "focusedmon"].indexOf(event.name) >= 0)
        Hyprland.refreshToplevels()
    }
  }

  IpcHandler {
    target: "ceid-widget"
    function debug(): string { return "wsEmpty=" + win.wsEmpty + " ws=" + (win.ws ? win.ws.id : "none") + " count=" + (win.ws && win.ws.toplevels ? win.ws.toplevels.values.length : -1) + " wanted=" + win.wanted }
    function refresh(): void { root.refresh() }
    function show(): void { cfg.hidden = false; root.save() }
    function hide(): void { cfg.hidden = true; root.save() }
    function toggle(): void { cfg.hidden = !cfg.hidden; root.save() }
    function reset(): void { cfg.x = -1; cfg.y = -1; cfg.size = 1.0; cfg.hidden = false; root.save() }
    function setMode(mode: string): void { cfg.mode = mode === "always" ? "always" : "empty"; root.save() }
  }

  // ---------------------------------------------------------------- window
  PanelWindow {
    id: win
    screen: Quickshell.screens.length ? Quickshell.screens[0] : null

    readonly property var hyprMon: screen ? Hyprland.monitorFor(screen) : null
    readonly property var ws: hyprMon ? hyprMon.activeWorkspace : null
    readonly property bool wsEmpty: !ws || !ws.toplevels || ws.toplevels.values.length === 0
    readonly property bool wanted: !!root.info && !cfg.hidden && (cfg.mode === "always" || wsEmpty || drag.active)
    readonly property real s: Math.max(0.7, Math.min(1.4, cfg.size))
    readonly property real w: (root.baseW + 12) * s
    readonly property real h: (card.height + 12) * s
    readonly property real defX: (screen ? screen.width : 1440) - w - 20
    readonly property real posX: cfg.x < 0 ? defX : Math.max(0, Math.min(cfg.x, (screen ? screen.width : 1440) - w))
    readonly property real posY: cfg.y < 0 ? 52 : Math.max(0, Math.min(cfg.y, (screen ? screen.height : 900) - 80))

    visible: wanted || card.opacity > 0.01
    anchors { top: true; left: true }
    margins { left: drag.active ? drag.x : posX; top: drag.active ? drag.y : posY }
    implicitWidth: w
    implicitHeight: h
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "ceid-widget"
    WlrLayershell.layer: WlrLayer.Bottom
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

    Item {
      id: scaler
      width: root.baseW + 12; height: card.height + 12
      scale: win.s
      transformOrigin: Item.TopLeft

      Rectangle {
        id: card
        x: 6; y: 6
        width: root.baseW
        height: body.implicitHeight + 36
        radius: 24
        color: Qt.rgba(Color.background.r, Color.background.g, Color.background.b, 0.62)
        border.width: 1
        border.color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.10)
        opacity: win.wanted ? 1 : 0
        scale: win.wanted ? (hover.containsMouse && !drag.active ? 1.012 : 1) : 0.96
        Behavior on height { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }
        Behavior on opacity { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: 260; easing.type: Easing.OutBack } }

        // drag to move, click to open, right click for settings
        MouseArea {
          id: hover
          anchors.fill: parent
          hoverEnabled: true
          acceptedButtons: Qt.LeftButton | Qt.RightButton
          cursorShape: drag.active ? Qt.ClosedHandCursor : Qt.PointingHandCursor
          property real gx0: 0; property real gy0: 0; property real wx0: 0; property real wy0: 0
          onPressed: function(m) {
            if (m.button !== Qt.LeftButton) return
            wx0 = win.posX; wy0 = win.posY
            gx0 = wx0 + m.x * win.s; gy0 = wy0 + m.y * win.s
            drag.x = wx0; drag.y = wy0
          }
          onPositionChanged: function(m) {
            if (!(m.buttons & Qt.LeftButton)) return
            var curX = (drag.active ? drag.x : wx0) + m.x * win.s, curY = (drag.active ? drag.y : wy0) + m.y * win.s
            var dx = curX - gx0, dy = curY - gy0
            if (!drag.active && Math.abs(dx) + Math.abs(dy) < 6) return
            drag.active = true
            drag.x = Math.max(0, Math.min(wx0 + dx, (win.screen ? win.screen.width : 1440) - win.w))
            drag.y = Math.max(0, Math.min(wy0 + dy, (win.screen ? win.screen.height : 900) - 80))
          }
          onReleased: function(m) {
            if (drag.active) { cfg.x = Math.round(drag.x); cfg.y = Math.round(drag.y); root.save(); drag.active = false; return }
            if (m.button === Qt.RightButton) root.settingsOpen = !root.settingsOpen
            else if (!root.settingsOpen) Quickshell.execDetached([root.home + "/.local/bin/ceid-dashboard"])
          }
        }
        QtObject { id: drag; property bool active: false; property real x: 0; property real y: 0 }

        Column {
          id: body
          x: 18; y: 18
          width: card.width - 36
          spacing: 14

          Item {
            width: parent.width; height: 18
            Text { text: "CEID"; color: Color.accent; font { family: root.font; pixelSize: 12; weight: Font.Bold; letterSpacing: 1.5 } anchors.verticalCenter: parent.verticalCenter }
            Text {
              anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
              text: root.online ? (root.info ? "Εβδομάδα " + root.info.week : "") : "εκκίνηση…"
              color: root.muted; font { family: root.font; pixelSize: 12 }
            }
          }

          // next up
          Rectangle {
            id: nextCard
            visible: !!(root.info && root.info.next)
            width: parent.width
            height: visible ? nextCol.implicitHeight + 24 : 0
            radius: 16
            readonly property var n: root.info ? root.info.next : null
            readonly property bool live: !!n && n.ts <= root.nowTs
            readonly property color c: root.cc(n)
            color: Qt.rgba(c.r, c.g, c.b, 0.18)
            Column {
              id: nextCol
              x: 14; y: 12; width: parent.width - 28; spacing: 3
              Text {
                text: !nextCard.n ? "" : nextCard.live ? "Τώρα · τελειώνει " + root.until(nextCard.n.te) : "Επόμενο · " + root.until(nextCard.n.ts)
                color: nextCard.c; font { family: root.font; pixelSize: 12; weight: Font.DemiBold }
              }
              Text {
                width: parent.width; wrapMode: Text.WordWrap
                text: nextCard.n ? nextCard.n.title : ""
                color: root.fg; font { family: root.font; pixelSize: 18; weight: Font.Bold; letterSpacing: -0.3 }
              }
              Text {
                text: nextCard.n ? nextCard.n.start + "–" + nextCard.n.end + (nextCard.n.room ? " · " + nextCard.n.room : "") : ""
                color: root.muted; font { family: root.font; pixelSize: 13 }
              }
              Item { width: 1; height: nextCard.live ? 6 : 0 }
              Rectangle {
                visible: nextCard.live
                width: parent.width; height: 4; radius: 2
                color: Qt.rgba(nextCard.c.r, nextCard.c.g, nextCard.c.b, 0.22)
                Rectangle {
                  height: parent.height; radius: 2; color: nextCard.c
                  width: nextCard.n ? parent.width * Math.max(0, Math.min(1, (root.nowTs - nextCard.n.ts) / Math.max(1, nextCard.n.te - nextCard.n.ts))) : 0
                  Behavior on width { NumberAnimation { duration: 900; easing.type: Easing.OutCubic } }
                }
              }
            }
          }

          // timeline
          Column {
            width: parent.width; spacing: 2
            visible: !!(root.info && root.info.entries.length)
            Text { text: root.info ? root.info.label : ""; color: root.muted; font { family: root.font; pixelSize: 12; weight: Font.DemiBold } bottomPadding: 4 }
            Repeater {
              model: root.info ? root.info.entries : []
              delegate: Item {
                required property var modelData
                width: parent ? parent.width : 0; height: Math.max(34, tlCol.implicitHeight + 6)
                opacity: modelData.te < root.nowTs ? 0.38 : 1
                Behavior on opacity { NumberAnimation { duration: 400 } }
                Text { width: 44; text: modelData.start; color: root.fg; font { family: root.font; pixelSize: 13; weight: Font.Medium } y: 2 }
                Rectangle { x: 48; y: 3; width: 3; height: parent.height - 6; radius: 1.5; color: root.cc(modelData) }
                Column {
                  id: tlCol
                  x: 60; width: parent.width - 60
                  Text { width: parent.width; wrapMode: Text.WordWrap; text: modelData.title; color: root.fg; font { family: root.font; pixelSize: 13; weight: Font.Medium } }
                  Text { width: parent.width; elide: Text.ElideRight; text: modelData.end + (modelData.room ? " · " + modelData.room : ""); color: root.muted; font { family: root.font; pixelSize: 11 } }
                }
              }
            }
          }

          Rectangle { width: parent.width; height: 1; color: root.faint; visible: !!(root.info && root.info.deadlines.length) }

          // deadlines
          Column {
            width: parent.width; spacing: 8
            visible: !!(root.info && root.info.deadlines.length)
            Text { text: "Προθεσμίες"; color: root.muted; font { family: root.font; pixelSize: 12; weight: Font.DemiBold } }
            Repeater {
              model: root.info ? root.info.deadlines : []
              delegate: Item {
                required property var modelData
                width: parent ? parent.width : 0; height: Math.max(30, dlTitle.implicitHeight + 4)
                readonly property int days: root.dayDiff(modelData.date)
                Column {
                  width: 30
                  Text { anchors.horizontalCenter: parent.horizontalCenter; text: +modelData.date.split("-")[2]; color: root.fg; font { family: root.font; pixelSize: 16; weight: Font.Medium } }
                  Text { anchors.horizontalCenter: parent.horizontalCenter; text: root.months[+modelData.date.split("-")[1] - 1]; color: root.red; font { family: root.font; pixelSize: 9; weight: Font.DemiBold } }
                }
                Rectangle { x: 38; y: 11; width: 7; height: 7; radius: 3.5; color: root.cc(modelData) }
                Text {
                  id: dlTitle
                  x: 52; width: parent.width - 52 - due.width - 8; anchors.verticalCenter: parent.verticalCenter
                  wrapMode: Text.WordWrap; text: modelData.title; color: root.fg; font { family: root.font; pixelSize: 13; weight: Font.Medium }
                }
                Text {
                  id: due; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                  text: root.dlLabel(modelData)
                  color: parent.days <= 2 ? root.red : parent.days <= 7 ? root.orange : root.muted
                  font { family: root.font; pixelSize: 12; weight: parent.days <= 7 ? Font.DemiBold : Font.Normal }
                }
              }
            }
          }

          Rectangle { width: parent.width; height: 1; color: root.faint; visible: !!(root.info && root.info.stats.avg) }

          // progress
          Item {
            id: prog
            width: parent.width; height: 58
            visible: !!(root.info && root.info.stats.avg)
            readonly property var st: root.info ? root.info.stats : null
            property real ring: 0
            property real avg: 0
            onStChanged: { if (st && st.avg) { ringAnim.to = st.ects / st.total; ringAnim.restart(); avgAnim.to = st.avg; avgAnim.restart() } }
            NumberAnimation { id: ringAnim; target: prog; property: "ring"; duration: 1100; easing.type: Easing.OutCubic }
            NumberAnimation { id: avgAnim; target: prog; property: "avg"; duration: 1100; easing.type: Easing.OutCubic }
            Shape {
              width: 56; height: 56
              preferredRendererType: Shape.CurveRenderer
              ShapePath {
                strokeColor: root.faint; strokeWidth: 6; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: 28; centerY: 28; radiusX: 24; radiusY: 24; startAngle: 0; sweepAngle: 360 }
              }
              ShapePath {
                strokeColor: root.green; strokeWidth: 6; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: 28; centerY: 28; radiusX: 24; radiusY: 24; startAngle: -90; sweepAngle: 360 * prog.ring }
              }
            }
            Text { width: 56; y: 20; horizontalAlignment: Text.AlignHCenter; text: prog.st ? Math.round(prog.ring * prog.st.total) : ""; color: root.fg; font { family: root.font; pixelSize: 13; weight: Font.Bold } }
            Column {
              x: 70; anchors.verticalCenter: parent.verticalCenter; spacing: 1
              Row {
                spacing: 6
                Text { id: avgText; text: root.fmt(prog.avg); color: root.fg; font { family: root.font; pixelSize: 26; weight: Font.Bold; letterSpacing: -0.8 } }
                Text { text: "μέσος όρος"; color: root.muted; font { family: root.font; pixelSize: 11 } anchors.baseline: avgText.baseline }
              }
              Text {
                text: prog.st ? prog.st.passed + " περασμένα · " + prog.st.failed + " χρωστούμενα · " + prog.st.ects + "/" + prog.st.total + " ECTS" : ""
                color: root.muted; font { family: root.font; pixelSize: 11 }
              }
            }
          }

          // settings row (right click)
          Column {
            width: parent.width; spacing: 8
            visible: root.settingsOpen
            Rectangle { width: parent.width; height: 1; color: root.faint }
            Text { text: "Ρυθμίσεις widget · σύρε για μετακίνηση"; color: root.muted; font { family: root.font; pixelSize: 11 } }
            Flow {
              width: parent.width; spacing: 6
              Repeater {
                model: [
                  { k: "mode", t: cfg.mode === "always" ? "Πάντα ορατό" : "Μόνο σε άδειο workspace" },
                  { k: "smaller", t: "−" }, { k: "bigger", t: "+" },
                  { k: "reset", t: "Επαναφορά" }, { k: "hide", t: "Απόκρυψη" }, { k: "close", t: "Τέλος" }
                ]
                delegate: Rectangle {
                  required property var modelData
                  height: 26; width: lbl.implicitWidth + 20; radius: 13
                  color: btn.containsMouse ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.16) : root.faint
                  Behavior on color { ColorAnimation { duration: 150 } }
                  Text { id: lbl; anchors.centerIn: parent; text: modelData.t; color: modelData.k === "hide" ? root.red : root.fg; font { family: root.font; pixelSize: 12; weight: Font.Medium } }
                  MouseArea {
                    id: btn; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: {
                      var k = parent.modelData.k
                      if (k === "mode") cfg.mode = cfg.mode === "always" ? "empty" : "always"
                      else if (k === "smaller") cfg.size = Math.max(0.7, Math.round((cfg.size - 0.1) * 10) / 10)
                      else if (k === "bigger") cfg.size = Math.min(1.4, Math.round((cfg.size + 0.1) * 10) / 10)
                      else if (k === "reset") { cfg.x = -1; cfg.y = -1; cfg.size = 1.0 }
                      else if (k === "hide") { cfg.hidden = true; root.settingsOpen = false }
                      else root.settingsOpen = false
                      root.save()
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
