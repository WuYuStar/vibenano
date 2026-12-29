import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import OvbRc003Settings 1.0

SettingsDialog {
    id: root
    objectName: "voiceRefineDialog"
    title: qsTr("云端文字规范化")
    titleNote: qsTr("本地识别完成后可选二次整理")
    dismissalEnabled: !SettingsController.voiceTextRefineTestBusy
    closeButtonObjectName: "voiceRefineCloseButton"
    preferredWidth: 540

    readonly property var presets: SettingsController.voiceTextRefinePresets
    readonly property var timeoutValues: [3.0, 4.5, 6.0, 8.0, 12.0]
    readonly property var timeoutLabels: [
        qsTr("3 秒"),
        qsTr("4.5 秒（默认）"),
        qsTr("6 秒"),
        qsTr("8 秒"),
        qsTr("12 秒")
    ]
    readonly property real maxFormHeight: root.parent
        ? Math.max(200, root.parent.height - 170)
        : 320

    property int draftPresetIndex: 0
    property int draftModeIndex: 0
    property int draftTimeoutIndex: 1
    property bool clearApiKeyFlag: false
    property string localErrorText: ""

    readonly property var activePreset:
        draftPresetIndex >= 0 && draftPresetIndex < presets.length
            ? presets[draftPresetIndex] : null

    function indexForTimeout(seconds) {
        let bestIndex = 1
        let bestDelta = 9999.0
        for (let i = 0; i < timeoutValues.length; i++) {
            const delta = Math.abs(timeoutValues[i] - Number(seconds))
            if (delta < bestDelta) {
                bestDelta = delta
                bestIndex = i
            }
        }
        return bestIndex
    }

    function isKnownPresetBaseUrl(value) {
        const trimmed = String(value || "").trim()
        if (trimmed.length === 0)
            return true
        for (let i = 0; i < presets.length; i++) {
            const presetUrl = String(presets[i].baseUrl || "").trim()
            if (presetUrl.length > 0 && presetUrl === trimmed)
                return true
        }
        return false
    }

    function isKnownPresetModel(value) {
        const trimmed = String(value || "").trim()
        if (trimmed.length === 0)
            return true
        for (let i = 0; i < presets.length; i++) {
            const presetModel = String(presets[i].model || "").trim()
            if (presetModel.length > 0 && presetModel === trimmed)
                return true
        }
        return false
    }

    function modeDescription(index) {
        switch (index) {
        case 1:
            return qsTr("去除“哎、嗯、就是”等口水词，修正同音错字与标点，严格保持原意。")
        case 2:
            return qsTr("将口述想法整理为清晰、有条理、可直接发送给 AI 的高质量提示词。")
        case 3:
            return qsTr("使用下方自定义系统提示词整理语音文本；请求失败或超时会自动回退原文。")
        case 0:
        default:
            return qsTr("直接输出本地 Fun-ASR-Nano 识别原文，不发起任何网络请求。")
        }
    }

    function currentPresetId() {
        return activePreset ? String(activePreset.id) : "aliyun_bailian"
    }

    function currentTimeoutSeconds() {
        return draftTimeoutIndex >= 0 && draftTimeoutIndex < timeoutValues.length
            ? timeoutValues[draftTimeoutIndex] : 4.5
    }

    function applyPresetSelection(index) {
        draftPresetIndex = index
        const chosen = index >= 0 && index < presets.length ? presets[index] : null
        if (!chosen)
            return
        if (String(chosen.baseUrl || "").length > 0 && isKnownPresetBaseUrl(baseUrlField.text))
            baseUrlField.text = String(chosen.baseUrl)
        if (String(chosen.model || "").length > 0 && isKnownPresetModel(modelField.text))
            modelField.text = String(chosen.model)
    }

    function runConnectionTest() {
        localErrorText = ""
        if (clearApiKeyFlag && apiKeyField.text.trim().length === 0) {
            localErrorText = qsTr("已标记清除密钥，请先粘贴新的 API Key 再测试。")
            return
        }
        SettingsController.testVoiceTextRefineConfig(
            currentPresetId(),
            baseUrlField.text,
            modelField.text,
            draftModeIndex,
            hotwordsField.text,
            customPromptArea.text,
            currentTimeoutSeconds(),
            apiKeyField.text
        )
    }

    function saveAndClose() {
        localErrorText = ""
        const result = SettingsController.saveVoiceTextRefineConfig(
            currentPresetId(),
            baseUrlField.text,
            modelField.text,
            draftModeIndex,
            hotwordsField.text,
            customPromptArea.text,
            currentTimeoutSeconds(),
            apiKeyField.text,
            clearApiKeyFlag
        )
        if (result && result.ok) {
            root.accept()
            return
        }
        localErrorText = result && result.message
            ? String(result.message) : qsTr("保存失败，请检查配置。")
    }

    onAboutToShow: {
        draftPresetIndex = SettingsController.voiceTextRefinePresetIndex
        draftModeIndex = SettingsController.voiceTextRefineModeIndex
        draftTimeoutIndex = indexForTimeout(SettingsController.voiceTextRefineTimeoutSeconds)
        presetCombo.currentIndex = Qt.binding(function() { return root.draftPresetIndex })
        modeCombo.currentIndex = Qt.binding(function() { return root.draftModeIndex })
        timeoutCombo.currentIndex = Qt.binding(function() { return root.draftTimeoutIndex })
        baseUrlField.text = SettingsController.voiceTextRefineBaseUrl
        modelField.text = SettingsController.voiceTextRefineModel
        apiKeyField.text = ""
        clearApiKeyFlag = false
        hotwordsField.text = SettingsController.voiceTextRefineHotwords
        customPromptArea.text = SettingsController.voiceTextRefineCustomPrompt
        localErrorText = ""
        SettingsController.clearVoiceTextRefineTestResult()
    }

    onAboutToHide: {
        apiKeyField.text = ""
        localErrorText = ""
    }

    contentItem: ColumnLayout {
        spacing: root.tokens.spacingMedium

        ScrollView {
            id: formScroll
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(formColumn.implicitHeight + 4, root.maxFormHeight)
            Layout.maximumHeight: root.maxFormHeight
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                id: formColumn
                width: formScroll.availableWidth
                spacing: root.tokens.spacingSmall

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("服务商")
                    noteText: root.activePreset ? String(root.activePreset.hint || "") : ""
                    SelectionComboBox {
                        id: presetCombo
                        objectName: "voiceRefinePresetCombo"
                        tokens: root.tokens
                        Layout.fillWidth: true
                        model: root.presets
                        textRole: "label"
                        currentIndex: root.draftPresetIndex
                        displayText: root.activePreset ? String(root.activePreset.label) : ""
                        enabled: !SettingsController.voiceTextRefineTestBusy
                        onActivated: function(index) {
                            root.applyPresetSelection(index)
                            currentIndex = Qt.binding(function() { return root.draftPresetIndex })
                        }
                        Accessible.name: qsTr("云端文字规范化服务商")
                    }
                }

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("接口地址")
                    CompactTextField {
                        id: baseUrlField
                        objectName: "voiceRefineBaseUrlField"
                        tokens: root.tokens
                        Layout.fillWidth: true
                        enabled: !SettingsController.voiceTextRefineTestBusy
                        placeholderText: qsTr("https://dashscope.aliyuncs.com/compatible-mode/v1")
                        Accessible.name: qsTr("OpenAI 兼容接口地址")
                    }
                }

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("模型名称")
                    CompactTextField {
                        id: modelField
                        objectName: "voiceRefineModelField"
                        tokens: root.tokens
                        Layout.fillWidth: true
                        enabled: !SettingsController.voiceTextRefineTestBusy
                        placeholderText: qsTr("例如 qwen-flash")
                        Accessible.name: qsTr("模型名称")
                    }
                }

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("API Key")
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: root.tokens.spacingSmall
                        CompactTextField {
                            id: apiKeyField
                            objectName: "voiceRefineApiKeyField"
                            tokens: root.tokens
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            enabled: !SettingsController.voiceTextRefineTestBusy
                            placeholderText: SettingsController.voiceTextRefineHasApiKey && !root.clearApiKeyFlag
                                ? qsTr("已加密保存（留空保持不变）")
                                : qsTr("粘贴 API Key（本机加密存储，不写入日志）")
                            onTextEdited: {
                                if (text.length > 0 && root.clearApiKeyFlag)
                                    root.clearApiKeyFlag = false
                            }
                            Accessible.name: qsTr("API Key")
                        }
                        CompactButton {
                            id: clearKeyButton
                            objectName: "voiceRefineClearKeyButton"
                            tokens: root.tokens
                            text: root.clearApiKeyFlag ? qsTr("取消清除") : qsTr("清除密钥")
                            enabled: !SettingsController.voiceTextRefineTestBusy
                                && (SettingsController.voiceTextRefineHasApiKey || root.clearApiKeyFlag)
                            onClicked: {
                                root.clearApiKeyFlag = !root.clearApiKeyFlag
                                if (root.clearApiKeyFlag)
                                    apiKeyField.text = ""
                            }
                        }
                    }
                }

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("整理模式")
                    noteText: root.modeDescription(root.draftModeIndex)
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: root.tokens.spacingSmall
                        SelectionComboBox {
                            id: modeCombo
                            objectName: "voiceRefineModeDialogCombo"
                            tokens: root.tokens
                            Layout.fillWidth: true
                            model: SettingsController.voiceTextRefineModeOptions
                            currentIndex: root.draftModeIndex
                            enabled: !SettingsController.voiceTextRefineTestBusy
                            onActivated: function(index) {
                                root.draftModeIndex = index
                                currentIndex = Qt.binding(function() { return root.draftModeIndex })
                            }
                            Accessible.name: qsTr("整理模式")
                        }
                        UiLabel {
                            tokens: root.tokens
                            kind: noteKind
                            text: qsTr("超时")
                        }
                        SelectionComboBox {
                            id: timeoutCombo
                            objectName: "voiceRefineTimeoutCombo"
                            tokens: root.tokens
                            Layout.preferredWidth: 112
                            model: root.timeoutLabels
                            currentIndex: root.draftTimeoutIndex
                            enabled: !SettingsController.voiceTextRefineTestBusy
                            onActivated: function(index) {
                                root.draftTimeoutIndex = index
                                currentIndex = Qt.binding(function() { return root.draftTimeoutIndex })
                            }
                            Accessible.name: qsTr("请求超时时间")
                        }
                    }
                }

                FormField {
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("常用词")
                    CompactTextField {
                        id: hotwordsField
                        objectName: "voiceRefineHotwordsField"
                        tokens: root.tokens
                        Layout.fillWidth: true
                        enabled: !SettingsController.voiceTextRefineTestBusy
                        placeholderText: qsTr("可选：项目名或专有名词，逗号分隔，如 VibeNano, Fun-ASR-Nano")
                        Accessible.name: qsTr("常用专有名词")
                    }
                }

                FormField {
                    visible: root.draftModeIndex === 3
                    tokens: root.tokens
                    titleColumnWidth: 74
                    titleText: qsTr("提示词")
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 84
                        radius: root.tokens.cornerRadiusControl
                        color: root.tokens.fieldBackground
                        border.width: root.tokens.hairlineWidth
                        border.color: customPromptArea.activeFocus
                            ? root.tokens.accent : root.tokens.border
                        ScrollView {
                            anchors.fill: parent
                            anchors.margins: 2
                            clip: true
                            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                            TextArea {
                                id: customPromptArea
                                objectName: "voiceRefineCustomPromptField"
                                enabled: !SettingsController.voiceTextRefineTestBusy
                                wrapMode: TextEdit.Wrap
                                color: root.tokens.textPrimary
                                placeholderTextColor: root.tokens.disabledText
                                selectionColor: root.tokens.accent
                                selectedTextColor: root.tokens.accentText
                                font.family: root.tokens.fontFamily
                                font.pixelSize: root.tokens.fontSizeControl
                                placeholderText: qsTr("输入系统提示词，要求只输出整理后的最终文本…")
                                background: Item {}
                                Accessible.name: qsTr("自定义系统提示词")
                            }
                        }
                    }
                }
            }
        }

        UiLabel {
            objectName: "voiceRefineErrorLabel"
            visible: root.localErrorText.length > 0
            tokens: root.tokens
            kind: noteKind
            color: root.tokens.errorColor
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: root.localErrorText
        }

        UiLabel {
            objectName: "voiceRefineTestStatusLabel"
            visible: SettingsController.voiceTextRefineTestMessage.length > 0
            tokens: root.tokens
            kind: noteKind
            color: SettingsController.voiceTextRefineTestBusy
                ? root.tokens.voiceAccent
                : SettingsController.voiceTextRefineTestOk
                    ? root.tokens.successColor
                    : root.tokens.errorColor
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: SettingsController.voiceTextRefineTestMessage
        }

        UiLabel {
            objectName: "voiceRefineTestPreviewLabel"
            visible: SettingsController.voiceTextRefineTestPreview.length > 0
            tokens: root.tokens
            kind: noteKind
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: qsTr("示例输出：") + SettingsController.voiceTextRefineTestPreview
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: root.tokens.spacingTiny
            spacing: root.tokens.spacingSmall

            CompactButton {
                objectName: "voiceRefineTestButton"
                tokens: root.tokens
                text: SettingsController.voiceTextRefineTestBusy
                    ? qsTr("测试中…") : qsTr("测试连接")
                enabled: !SettingsController.voiceTextRefineTestBusy
                onClicked: root.runConnectionTest()
            }

            Item { Layout.fillWidth: true }

            CompactButton {
                objectName: "voiceRefineCancelButton"
                tokens: root.tokens
                compactMinimumWidth: root.tokens.buttonWidth4Chars
                text: qsTr("取消")
                enabled: !SettingsController.voiceTextRefineTestBusy
                onClicked: root.reject()
            }

            CompactButton {
                objectName: "voiceRefineSaveButton"
                tokens: root.tokens
                compactMinimumWidth: root.tokens.buttonWidth4Chars
                text: qsTr("保存")
                highlighted: true
                enabled: !SettingsController.voiceTextRefineTestBusy
                onClicked: root.saveAndClose()
            }
        }
    }
}
