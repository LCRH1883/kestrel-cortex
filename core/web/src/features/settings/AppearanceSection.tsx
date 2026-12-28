import { Radio } from "antd";
import { setAppearance, useAppearance, type Appearance } from "@caseorg/ui/tokens/appearance";
import { PALETTE, type Mode } from "@caseorg/ui/tokens/palette";
import { Block, SettingRow } from "./SettingsParts";

/** The app in small, in one theme: sidebar, page, a blue button and two lines of text. */
function Picture({ mode, from = 0 }: { mode: Mode; from?: number }) {
  const c = PALETTE[mode];
  return (
    <svg x={from} y="0" width={150 - from} height="72" viewBox={`${from} 0 ${150 - from} 72`}>
      <rect width="150" height="72" fill={c.side} />
      <rect x="38" y="8" width="112" height="64" fill={c.centre} />
      {[14, 24, 34].map((y) => <rect key={y} x="8" y={y} width="22" height="4" rx="2" fill={c["line-strong"]} />)}
      <rect x="48" y="18" width="40" height="5" rx="2" fill={c["line-strong"]} />
      <rect x="112" y="15" width="24" height="10" rx="3" fill={c.accent} />
      <rect x="48" y="32" width="84" height="3" rx="1.5" fill={c["line-strong"]} />
      <rect x="48" y="42" width="70" height="3" rx="1.5" fill={c["line-strong"]} />
    </svg>
  );
}

const THEMES: { value: Appearance["theme"]; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "Same as the computer" },
];

/** Settings › General › Appearance: theme, row height and motion. Applies at once and is remembered on this computer. */
export function AppearanceBlock() {
  const look = useAppearance();
  return (
    <Block title="Appearance" hint="Changes this computer only. Document pages always stay white, as paper.">
      <div className="set-row-label">Theme</div>
      <Radio.Group aria-label="Theme" value={look.theme} onChange={(e) => setAppearance({ theme: e.target.value })}>
        <div className="set-themes">
          {THEMES.map((t) => (
            <div key={t.value} className="set-theme">
              <svg
                className="set-theme-picture"
                viewBox="0 0 150 72"
                aria-hidden
                onClick={() => setAppearance({ theme: t.value })}
              >
                <Picture mode={t.value === "dark" ? "dark" : "light"} />
                {t.value === "system" && <Picture mode="dark" from={75} />}
              </svg>
              <Radio value={t.value}>{t.label}</Radio>
            </div>
          ))}
        </div>
      </Radio.Group>
      <div className="set-gap">
        <SettingRow label="Row height" hint="Comfortable is easier to read. Compact shows more rows.">
          <Radio.Group
            className="set-radios"
            aria-label="Row height"
            value={look.rows}
            onChange={(e) => setAppearance({ rows: e.target.value })}
            options={[
              { value: "comfortable", label: "Comfortable" },
              { value: "compact", label: "Compact" },
            ]}
          />
        </SettingRow>
        <SettingRow label="Motion" hint="With less motion, panels and menus appear at once, without sliding.">
          <Radio.Group
            className="set-radios"
            aria-label="Motion"
            value={look.motion}
            onChange={(e) => setAppearance({ motion: e.target.value })}
            options={[
              { value: "system", label: "Same as the computer" },
              { value: "reduce", label: "Less motion" },
            ]}
          />
        </SettingRow>
      </div>
    </Block>
  );
}
