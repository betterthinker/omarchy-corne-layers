import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A sheet with the Corne's layers, read from the board each time it opens
// (corne-keymap.py, read-only Vial queries). Left/Right or the number keys
// switch layer, Esc or a click outside closes it.
Item {
  id: root

  property var shell: null
  property var manifest: null

  property bool opened: false
  property var keymap: null
  property int layerIndex: 0
  property bool loading: false
  // Only say "reading" when a read is slow, so a quick open never flashes it.
  property bool slowRead: false

  readonly property string cachePath: (Quickshell.env("XDG_CACHE_HOME") || (Quickshell.env("HOME") + "/.cache"))
    + "/io.github.betterthinker.corne-layers/keymap.json"

  readonly property var layers: keymap && Array.isArray(keymap.layers) ? keymap.layers : []
  readonly property var currentLayer: layers.length > 0 ? layers[Math.min(layerIndex, layers.length - 1)] : null
  readonly property var baseLayer: layers.length > 0 ? layers[0] : null

  readonly property real unit: Math.min(Style.space(58),
    (Math.min(Style.space(1000), panel.width - Style.gapsOut * 4) - Style.spacing.panelPadding * 2)
      / Math.max(1, keymap && keymap.width ? keymap.width : 15.5))

  function open(payloadJson) {
    root.opened = true
    root.layerIndex = 0
    root.loading = true
    root.slowRead = false
    slowTimer.restart()
    // Draw the last keymap read straight away; the live read replaces it.
    if (!root.keymap) root.keymap = root.parseKeymap(cachedKeymap.text())
    readProc.running = true
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
  }

  function close() { root.opened = false }

  function dismiss() {
    root.opened = false
    if (root.shell && typeof root.shell.hide === "function")
      root.shell.hide((root.manifest && root.manifest.id) || "io.github.betterthinker.corne-layers")
  }

  function toggle() {
    if (root.opened) root.dismiss()
    else root.open("{}")
  }

  function layerName(layer) {
    if (!layer) return ""
    if (layer.role) return strings.t("layer." + layer.role)
    return strings.t("layer.other").arg(layer.index)
  }

  function parseKeymap(text) {
    try {
      const raw = String(text || "")
      if (raw.length > 204800) return null  // the helper never writes more than 200 KB
      const data = JSON.parse(raw)
      return data && Array.isArray(data.layers) && data.layers.length > 0 ? data : null
    } catch (e) {
      return null
    }
  }

  function step(delta) {
    if (root.layers.length === 0) return
    root.layerIndex = (root.layerIndex + delta + root.layers.length) % root.layers.length
  }

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Process {
    id: readProc
    command: ["python3", "-I", Qt.resolvedUrl("corne-keymap.py").toString().replace("file://", "")]
    stdout: StdioCollector { id: readOut }
    onExited: function() {
      root.loading = false
      slowTimer.stop()
      const data = root.parseKeymap(readOut.text)
      if (data) root.keymap = data
      else if (!root.keymap) root.keymap = null
    }
  }

  FileView {
    id: cachedKeymap
    path: root.cachePath
    blockLoading: true
    printErrors: false
  }

  Timer {
    id: slowTimer
    interval: 400
    onTriggered: root.slowRead = true
  }

  OverlayWindow {
    id: panel
    shown: root.opened
    WlrLayershell.namespace: "io.github.betterthinker.corne-layers"

    Rectangle {
      anchors.fill: parent
      color: Commons.Color.menu.scrim
    }

    MouseArea {
      anchors.fill: parent
      onClicked: root.dismiss()
    }

    BorderSurface {
      id: card
      anchors.centerIn: parent
      width: content.implicitWidth + Style.spacing.panelPadding * 2
      height: content.implicitHeight + Style.spacing.panelPadding * 2
      radius: Style.cornerRadius
      color: Commons.Color.menu.background
      borderSpec: Border.surfaceSpec("menu", "border", Commons.Color.menu.border, Math.max(1, Style.space(2)))

      MouseArea { anchors.fill: parent; onClicked: {} }

      Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true
        Keys.priority: Keys.BeforeItem
        Keys.onPressed: function(event) {
          var key = Util.readingKey(event, true)
          if (event.key === Qt.Key_Escape) root.dismiss()
          else if (key === Qt.Key_Left || event.key === Qt.Key_Backtab) root.step(-1)
          else if (key === Qt.Key_Right || event.key === Qt.Key_Tab) root.step(1)
          else if (event.key >= Qt.Key_1 && event.key <= Qt.Key_9 && event.key - Qt.Key_1 < root.layers.length)
            root.layerIndex = event.key - Qt.Key_1
          else return
          event.accepted = true
        }
      }

      Column {
        id: content
        x: Style.spacing.panelPadding
        y: Style.spacing.panelPadding
        spacing: Style.spacing.md

        // Title and one tab per layer.
        Row {
          spacing: Style.spacing.md

          Text {
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: root.keymap ? root.keymap.name : "Corne"
            color: Commons.Color.menu.text
            font.family: Style.font.family
            font.pixelSize: Style.font.subtitle
            font.bold: true
          }

          Repeater {
            model: root.layers
            Button {
              required property var modelData
              required property int index
              text: (index + 1) + " " + root.layerName(modelData)
              selected: index === root.layerIndex
              onClicked: root.layerIndex = index
            }
          }
        }

        // The keyboard, keys placed by their centers so the thumb keys can turn.
        Item {
          id: board
          visible: root.currentLayer !== null
          width: root.keymap ? root.keymap.width * root.unit : 0
          height: root.keymap ? root.keymap.height * root.unit : 0

          Repeater {
            model: root.currentLayer ? root.currentLayer.keys : []

            Rectangle {
              id: keycap
              required property var modelData
              required property int index

              // A transparent key falls through to the base layer: show that, faded.
              readonly property bool fallsThrough: modelData.kind === "trans" && root.layerIndex > 0
              readonly property string shown: fallsThrough && root.baseLayer
                ? String(root.baseLayer.keys[index].label) : String(modelData.label)
              readonly property bool layerKey: modelData.kind === "layer"
              readonly property bool empty: modelData.kind === "none" || (modelData.kind === "trans" && root.layerIndex === 0)

              width: modelData.w * root.unit - Style.space(4)
              height: modelData.h * root.unit - Style.space(4)
              x: modelData.cx * root.unit - width / 2
              y: modelData.cy * root.unit - height / 2
              rotation: modelData.r || 0
              radius: Style.space(6)
              color: layerKey ? Commons.Color.menu.selectedBackground : "transparent"
              border.width: Math.max(1, Style.space(1))
              border.color: Commons.Color.menu.text
              opacity: empty ? 0.18 : (fallsThrough ? 0.4 : 1)

              Text {
                anchors.fill: parent
                anchors.margins: Style.space(2)
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                textFormat: Text.PlainText
                text: keycap.shown
                wrapMode: Text.WrapAnywhere
                maximumLineCount: 2
                fontSizeMode: Text.Fit
                minimumPixelSize: Math.max(6, Style.font.bodySmall * 0.7)
                color: keycap.layerKey ? Commons.Color.menu.selectedText : Commons.Color.menu.text
                font.family: Style.font.family
                font.pixelSize: keycap.shown.length > 2 ? Style.font.bodySmall : Style.font.body
                font.bold: keycap.shown.length <= 2
              }
            }
          }
        }

        Text {
          visible: root.currentLayer === null
          textFormat: Text.PlainText
          text: root.loading ? strings.t("loading") : strings.t("error")
          opacity: root.loading && !root.slowRead ? 0 : 1
          color: Commons.Color.menu.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Text {
          textFormat: Text.PlainText
          text: root.keymap && root.keymap.live === false
            ? strings.t("offline")
            : strings.t("hint").arg(Math.max(1, root.layers.length))
          color: Commons.Color.menu.text
          opacity: 0.6
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
      }
    }
  }
}
