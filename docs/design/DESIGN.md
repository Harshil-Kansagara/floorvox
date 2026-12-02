---
name: FloorVox Industrial Voice
colors:
  surface: '#f8f9ff'
  surface-dim: '#cbdbf5'
  surface-bright: '#f8f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#eff4ff'
  surface-container: '#e5eeff'
  surface-container-high: '#dce9ff'
  surface-container-highest: '#d3e4fe'
  on-surface: '#0b1c30'
  on-surface-variant: '#44474e'
  inverse-surface: '#213145'
  inverse-on-surface: '#eaf1ff'
  outline: '#74777f'
  outline-variant: '#c4c6cf'
  surface-tint: '#4b5f84'
  primary: '#001432'
  on-primary: '#ffffff'
  primary-container: '#13294b'
  on-primary-container: '#7d91b9'
  inverse-primary: '#b2c7f1'
  secondary: '#994700'
  on-secondary: '#ffffff'
  secondary-container: '#fd8120'
  on-secondary-container: '#602a00'
  tertiary: '#001a06'
  on-tertiary: '#ffffff'
  tertiary-container: '#003112'
  on-tertiary-container: '#41a35b'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#d7e3ff'
  primary-fixed-dim: '#b2c7f1'
  on-primary-fixed: '#021b3d'
  on-primary-fixed-variant: '#33476a'
  secondary-fixed: '#ffdbc8'
  secondary-fixed-dim: '#ffb68a'
  on-secondary-fixed: '#321300'
  on-secondary-fixed-variant: '#743500'
  tertiary-fixed: '#95f8a7'
  tertiary-fixed-dim: '#79db8d'
  on-tertiary-fixed: '#00210a'
  on-tertiary-fixed-variant: '#005323'
  background: '#f8f9ff'
  on-background: '#0b1c30'
  surface-variant: '#d3e4fe'
typography:
  headline-xl:
    fontFamily: Hanken Grotesk
    fontSize: 32px
    fontWeight: '800'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-xl-mobile:
    fontFamily: Hanken Grotesk
    fontSize: 26px
    fontWeight: '800'
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Hanken Grotesk
    fontSize: 24px
    fontWeight: '700'
    lineHeight: 32px
    letterSpacing: -0.01em
  headline-lg-mobile:
    fontFamily: Hanken Grotesk
    fontSize: 20px
    fontWeight: '700'
    lineHeight: 28px
    letterSpacing: -0.01em
  headline-md:
    fontFamily: Hanken Grotesk
    fontSize: 18px
    fontWeight: '700'
    lineHeight: 24px
  body-lg:
    fontFamily: Hanken Grotesk
    fontSize: 18px
    fontWeight: '500'
    lineHeight: 26px
  body-md:
    fontFamily: Hanken Grotesk
    fontSize: 16px
    fontWeight: '500'
    lineHeight: 24px
  body-sm:
    fontFamily: Hanken Grotesk
    fontSize: 14px
    fontWeight: '600'
    lineHeight: 20px
  label-lg:
    fontFamily: Hanken Grotesk
    fontSize: 16px
    fontWeight: '700'
    lineHeight: 20px
    letterSpacing: 0.04em
  label-md:
    fontFamily: Hanken Grotesk
    fontSize: 14px
    fontWeight: '700'
    lineHeight: 18px
    letterSpacing: 0.05em
  label-sm:
    fontFamily: Hanken Grotesk
    fontSize: 12px
    fontWeight: '800'
    lineHeight: 16px
    letterSpacing: 0.06em
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter: 1rem
  gutter-desktop: 1.5rem
  margin: 1rem
  margin-desktop: 2rem
  space-xs: 0.375rem
  space-sm: 0.75rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2rem
  space-2xl: 3rem
---

## Brand & Style

This design system is engineered specifically for CNC machine shop shift supervisors operating on active plant floors across India. The environment is harsh: ambient acoustic noise exceeding 85dB, oil mist, varying ambient daylight and fluorescent factory illumination, and users wearing heavy nitrile or cut-resistant Kevlar gloves.

The UI philosophy merges utilitarian functionalism with high-contrast rugged industrial ergonomics. The tone is authoritative, fail-safe, and immediate. It prioritizes zero ambiguity, immediate status verification, and tactile confidence under physical constraints.

Key visual principles:
- **High-Visibility Industrial Utility:** Thick structural boundaries, bold contrast ratios exceeding WCAG AAA for critical telemetry, and heavy visual weights that cut through glare and screen grime.
- **Fail-Safe Affirmation:** Voice workflows demand explicit, glanceable visual confirmations (e.g., bilingual state verification like "Haan / Confirmed").
- **Gloved Touch Architecture:** Absolute minimum touch zones of 56px with generous tap target padding (64px+ for primary machine toggles and push-to-talk triggers).

## Colors

The palette directly references industrial machinery, shop safety markings, and high-visibility factory signage:

- **Primary (`#13294B` - Deep Industrial Navy):** Anchors headers, critical structural frames, primary push-to-talk resting states, and high-emphasis telemetry labels. Delivers severe, grounded contrast against light canvas backgrounds.
- **Secondary (`#E8710A` - Safety Amber/Orange):** Designates active alerts, pending machine intervention, active microphone recording states, and shift-critical warnings.
- **Tertiary (`#15803D` - Precision Green / 'Haan' Confirmation):** The affirmative verification tone. Used for verified voice inputs, tolerance passes, active CNC cycle status, and positive execution triggers.
- **Neutral Palette:** 
  - Canvas / Surface Base: `#F8FAFC` to `#F1F5F9` (clean, glare-resistant light shop neutrals).
  - Surface Card / Raised: `#FFFFFF`.
  - Machine Border / Division Grey: `#CBD5E1` and `#94A3B8` (high-visibility structural lines).
  - High-Contrast Text: `#0F172A` (ensuring readability through dirty screen protectors and direct factory lighting).

Surfaces avoid faint grey-on-white separations; contrast is maintained through explicit borders and tonal block shifts.

## Typography

The typographic engine uses **Hanken Grotesk**, a neo-grotesque sans-serif with geometric stability, open apertures, tall x-height, and robust stroke consistency reminiscent of precision drafting and industrial signage.

Key typographic rules:
- **Weight Threshold:** Never render critical operational text below weight `500` (Medium). Body copy defaults to `500` or `600` to prevent visual dropout under oil smudges or low-quality mobile screens.
- **Uppercase Labels:** System metrics, machine codes (e.g., `VMC-04`, `G71-ROUGHING`), and status badges leverage uppercase rendering with positive letter tracking (`0.04em` to `0.06em`) to prevent glyph ambiguity.
- **Numbers and Dimensions:** Numeric readouts use tabular alignment characteristics where applicable to ensure spindle speeds, feed rates, and part counts do not shift layout boundaries during live updates.

## Layout & Spacing

The layout operates on a mobile-first fluid grid optimized for one-handed thumb reach and heavy gloved tapping:

- **Mobile Canvas (360px - 599px):** 4-column layout with 16px (`1rem`) outer margins and 16px gutters. Fixed bottom utility dock reserved for the primary Voice Push-To-Talk (PTT) interface.
- **Tablet / Rugged Terminal (600px - 1023px):** 8-column layout with 24px outer margins. Splits into dual-pane monitoring: left panel for voice transcript feed and machine status; right panel for active CNC part programs and alert resolution.
- **Desktop / Shop Kiosk (1024px+):** 12-column fixed-max layout (1280px max constraint), 32px (`2rem`) margins.

Spacing Rhythm:
- Component internal padding strictly follows an 8px base rhythm (`space-sm: 12px`, `space-md: 16px`, `space-lg: 24px`).
- Vertical separation between distinct interactive blocks is enforced at a minimum of 16px to prevent accidental adjacent trigger strikes during gloved usage.

## Elevation & Depth

Given the high ambient lighting of machine shops, traditional diffused shadows wash out and lose definition. Visual hierarchy relies on **structural containment, border contrasts, and crisp mechanical offsets**:

- **Borders over Shadows:** All containers, cards, and modal surfaces use a solid 2px border in `#CBD5E1` (resting) or `#13294B` (active/selected).
- **Hard Mechanical Offset:** Floating action controls and primary interaction cards employ a hard, zero-blur industrial drop: `0px 3px 0px 0px #0F172A`. This communicates tactile push-button physics.
- **Layering Levels:**
  - *Floor Base (0):* Screen canvas in `#F1F5F9`.
  - *Station Plate (1):* Machine monitoring cards in `#FFFFFF` with 2px solid `#CBD5E1` border.
  - *Raised Deck (2):* Active voice dialog drawer and modals in `#FFFFFF` with 2px solid `#13294B` and `0px 4px 0px #0F172A`.
  - *Emergency / Override (3):* Safety-critical interlocks framed with 3px solid `#E8710A` and high-contrast tinted backdrops.

## Shapes

The design system uses a strict **Soft / Industrial Machined (`roundedness: 1`)** geometry:

- **Standard Elements (Buttons, Inputs, Metric Tiles):** `0.25rem` (4px) corner radius. This evokes chamfered metal plating, stamped steel, and heavy-duty shop-floor digital tooling.
- **Cards and Panels:** `rounded-lg` (8px / `0.5rem`) to maintain clear compartmental boundaries.
- **Exception - Push-To-Talk (PTT) Actuator:** The floating voice button is a continuous rounded polygon or circular disc (min 72px diameter) to distinguish direct acoustic input from standard mechanical form components.

## Components

### Buttons & Voice Triggers
- **Primary PTT Voice Button:** Minimum size 72px x 72px on mobile. Deep navy background (`#13294B`), bright white microphone icon, with a 3px outer ring in Safety Orange (`#E8710A`) pulsing on active capture. Displays explicit "BOLIYE / SPEAK" badge directly above or inside the button.
- **Action Buttons:** Minimum height 56px. 
  - *Confirm ("Haan / Proceed"):* Background `#15803D`, text `#FFFFFF`, 2px solid `#166534`, text bold uppercase `label-lg`.
  - *Cancel ("Rukiye / Abort"):* Background `#FFFFFF`, text `#0F172A`, 2px solid `#94A3B8`.
  - *State Press Feedback:* Active state compresses downward by 2px with elimination of bottom shadow for clear tactile feedback.

### Status Chips & Badges
- Minimum height 36px, horizontal padding 12px. Heavy borders (1.5px solid).
- **Run/Active:** Background `#DCFCE7`, border `#15803D`, text `#14532D`.
- **Warning/Tool Wear:** Background `#FFEDD5`, border `#E8710A`, text `#9A3412`.
- **Alarm/Crash:** Background `#FEE2E2`, border `#DC2626`, text `#991B1B`.

### Telemetry Cards
- White background, 2px solid `#CBD5E1` border, 16px padding.
- Card header features machine ID in monospace-like heavy uppercase (`headline-md`) alongside machine type (e.g., "5-AXIS MILL 02").
- Key metrics (OEE, Spindle Load %, Cycle Remaining) use stacked layouts: small uppercase label above, high-visibility numeric value below.

### Voice Confirmation Dialogue Drawer
- Anchored to viewport bottom.
- Displays raw phonetic transcript immediately, followed by parsed machine command card (e.g., `COMMAND: TOOL OFFSET X +0.02mm`).
- Provides binary oversized touch controls ("HAAN / YES" vs "NAHI / EDIT") spanning full width at 64px height each.

### Checkboxes & Toggle Switches
- Checkbox size: 32px x 32px minimum hit box with 48px touch padding. 2px solid `#13294B` border with high-contrast check mark (3px stroke thickness).
- Toggle switch: 64px width x 36px height with prominent sliding circular thumb (28px).

### Input Fields
- Minimum height 56px with 2px borders (`#94A3B8` resting, `#13294B` focused with 3px `#E8710A` focus accent ring).
- Font size 18px (`body-lg`) to prevent iOS/Android zoom behaviors and guarantee readability from arm's length.