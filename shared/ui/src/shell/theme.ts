import type { ThemeConfig } from "antd";

/**
 * One theme for the whole workbench.
 *
 * Dense but readable: Inter 14/20 base text, 28px rows, 30px controls, 4/8px spacing.
 * Base tokens are set by hand: antd's compactAlgorithm shrinks text to 12px, too small for long reading.
 * Greys are warm and low-chroma; every text grey passes 4.5:1 on every surface it sits on.
 */
export const FONT_SANS = "'Inter Variable', 'Pretendard Variable', system-ui, -apple-system, 'Segoe UI', sans-serif";
export const FONT_SERIF = "'Source Serif 4 Variable', 'Noto Serif KR Variable', Georgia, serif";
export const FONT_MONO = "'JetBrains Mono Variable', ui-monospace, 'SF Mono', Menlo, monospace";

export const ACCENT = "#2f5d8a";
/** Privileged: the user's own "not for court" tag. Never used for anything else. */
export const PRIVILEGED = "#a14a10";

const TEXT = "#1c1e21";
const TEXT_2 = "#4b5058";
const TEXT_3 = "#5f656d";
const LINE = "#e7e6e2";
const LINE_STRONG = "#d8d6d0";
const GROUND = "#f4f4f2";
const HOVER = "#ebeae6";
const SELECTED = "#e7eef7";

export const theme: ThemeConfig = {
  token: {
    colorPrimary: ACCENT,
    colorLink: ACCENT,
    colorText: TEXT,
    colorTextSecondary: TEXT_2,
    colorTextTertiary: TEXT_3,
    colorTextDescription: TEXT_2,
    colorTextPlaceholder: "#6f747b",
    colorBorder: LINE_STRONG,
    colorBorderSecondary: LINE,
    colorSplit: LINE,
    colorBgLayout: GROUND,
    colorBgContainer: "#ffffff",
    colorFillAlter: "#fafaf8",
    controlItemBgHover: HOVER,
    controlItemBgActive: SELECTED,
    controlItemBgActiveHover: "#dfe8f3",
    colorSuccess: "#1a7f37",
    colorWarning: "#9a6700",
    colorError: "#b42318",
    fontFamily: FONT_SANS,
    fontFamilyCode: FONT_MONO,
    fontSize: 14,
    lineHeight: 20 / 14,
    fontSizeSM: 13,
    fontSizeLG: 15,
    fontSizeHeading4: 18,
    fontSizeHeading5: 15,
    controlHeight: 30,
    controlHeightSM: 26,
    controlHeightLG: 34,
    borderRadius: 6,
    borderRadiusSM: 4,
    borderRadiusLG: 8,
    borderRadiusXS: 3,
    lineWidthFocus: 2,
    motionDurationFast: "0.1s",
    motionDurationMid: "0.15s",
    motionDurationSlow: "0.2s",
    boxShadow: "0 6px 16px rgba(28, 30, 33, 0.08), 0 1px 3px rgba(28, 30, 33, 0.06)",
    boxShadowSecondary: "0 6px 16px rgba(28, 30, 33, 0.08), 0 1px 3px rgba(28, 30, 33, 0.06)",
    padding: 12,
    paddingSM: 8,
    paddingXS: 4,
    paddingLG: 16,
    margin: 12,
    marginSM: 8,
    marginXS: 4,
    marginLG: 16,
  },
  components: {
    // The gap between panels is the divider: a 6px strip of ground, accent line on hover and focus.
    Splitter: { splitBarSize: 2, splitTriggerSize: 8, splitBarDraggableSize: 0 },
    Menu: { itemHeight: 28, itemMarginInline: 6, itemBorderRadius: 6, collapsedWidth: 44 },
    Tree: { titleHeight: 26, nodeSelectedBg: SELECTED, nodeHoverBg: HOVER },
    Table: {
      cellPaddingBlockSM: 5,
      cellPaddingInlineSM: 12,
      cellPaddingBlock: 6,
      cellPaddingInline: 12,
      headerBg: "#ffffff",
      headerColor: TEXT_2,
      headerSplitColor: "transparent",
      borderColor: "#efeee9",
      rowHoverBg: "#fafaf8",
      rowSelectedBg: SELECTED,
      rowSelectedHoverBg: "#dfe8f3",
    },
    Tabs: {
      horizontalItemPaddingSM: "6px 0",
      horizontalMargin: "0",
      titleFontSizeSM: 14,
      titleFontSize: 14,
      horizontalItemGutter: 18,
      itemColor: TEXT_2,
      itemSelectedColor: TEXT,
      itemHoverColor: TEXT,
      inkBarColor: ACCENT,
    },
    Segmented: { itemSelectedBg: "#ffffff", trackBg: "#eae9e5", trackPadding: 2 },
    Descriptions: { itemPaddingBottom: 4, titleMarginBottom: 8 },
    Drawer: { paddingLG: 16 },
    Modal: { paddingContentHorizontalLG: 16 },
    Tag: { defaultBg: "#f4f4f2", defaultColor: TEXT_2 },
    Button: { fontWeight: 500, primaryShadow: "none", defaultShadow: "none", dangerShadow: "none" },
  },
};
