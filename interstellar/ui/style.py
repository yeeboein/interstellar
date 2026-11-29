"""Interstellar's purple theme (GTK 3 CSS)."""

CSS = b"""
@define-color is_bg #0e0b1e;
@define-color is_surface #141029;
@define-color is_card #1b1636;
@define-color is_card_hover #221c44;
@define-color is_border rgba(167, 139, 250, 0.12);
@define-color is_text #efeaff;
@define-color is_dim #a59cc9;
@define-color is_faint #6f6792;
@define-color is_accent #8b5cf6;
@define-color is_accent_hi #a78bfa;
@define-color is_pink #d946ef;
@define-color is_good #4ade80;
@define-color is_warn #fbbf24;
@define-color is_bad #f87171;

/* ---------- base ---------- */
window.interstellar, window.interstellar.background,
window.interstellar .content-area {
    background-color: @is_bg;
    color: @is_text;
}
window.interstellar label { color: @is_text; }
window.interstellar .dim { color: @is_dim; }
window.interstellar .faint { color: @is_faint; }

/* ---------- header bar ---------- */
window.interstellar headerbar {
    background-image: none;
    background-color: @is_surface;
    border: none;
    border-bottom: 1px solid @is_border;
    box-shadow: none;
    min-height: 46px;
    padding: 0 8px;
}
window.interstellar headerbar .title { font-weight: 800; font-size: 14px; color: @is_text; }
window.interstellar headerbar .subtitle { color: @is_dim; }
window.interstellar headerbar button {
    background-image: none; background-color: transparent; border: none; box-shadow: none;
    color: @is_dim; border-radius: 9px; padding: 4px 8px;
}
window.interstellar headerbar button:hover { background-color: rgba(167,139,250,0.12); color: @is_text; }

/* ---------- sidebar ---------- */
.sidebar {
    background-image: linear-gradient(180deg, #1d1546 0%, #130f2c 55%, #0e0b1e 100%);
    border-right: 1px solid @is_border;
}
.brand-name { font-size: 19px; font-weight: 900; color: #ffffff; }
.brand-by { font-size: 11px; color: @is_accent_hi; font-weight: 700; }
.sidebar list { background-color: transparent; }
.sidebar list row {
    padding: 10px 12px; margin: 2px 12px; border-radius: 12px;
    background-color: transparent; color: @is_dim;
    transition: all 150ms ease-out;
}
.sidebar list row label { color: @is_dim; font-weight: 600; }
.sidebar list row image { color: @is_faint; }
.sidebar list row:hover { background-color: rgba(167,139,250,0.08); }
.sidebar list row:hover label { color: @is_text; }
.sidebar list row:selected {
    background-image: linear-gradient(90deg, rgba(139,92,246,0.55), rgba(217,70,239,0.18));
    box-shadow: 0 4px 16px rgba(139,92,246,0.25);
}
.sidebar list row:selected label, .sidebar list row:selected image { color: #ffffff; }
.sidebar .section { font-size: 10px; font-weight: 800; color: @is_faint; margin: 14px 26px 4px 26px; }
.badge {
    background-image: linear-gradient(90deg, @is_accent, @is_pink);
    color: #fff; border-radius: 99px; padding: 0 7px; font-size: 10px; font-weight: 800;
    min-width: 10px;
}
.sidebar-footer { color: @is_faint; font-size: 11px; }

/* ---------- hero ---------- */
.hero {
    background-image: linear-gradient(115deg, #4c1d95 0%, #6d28d9 45%, #a21caf 100%);
    border-radius: 20px; padding: 22px 24px;
    box-shadow: 0 10px 30px rgba(109,40,217,0.35);
}
.hero label { color: #ffffff; }
.hero-title { font-size: 24px; font-weight: 900; }
.hero-sub { color: rgba(255,255,255,0.82); font-size: 13px; }

.hero entry.hero-entry {
    background-color: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.28);
    color: #ffffff; min-height: 44px; font-size: 14px;
}
.hero entry.hero-entry:focus { background-color: rgba(255,255,255,0.20); border-color: #ffffff; box-shadow: none; }
.hero entry.hero-entry image { color: #ffffff; }
window.interstellar .hero button.light {
    background-image: none; background-color: #ffffff; border: none; padding: 8px 20px; min-height: 28px;
}
window.interstellar .hero button.light label, window.interstellar .hero button.light image { color: #6d28d9; font-weight: 800; }
window.interstellar .hero button.light:hover { background-color: #f3e8ff; }
window.interstellar button.chip {
    background-color: @is_card; border: 1px solid @is_border; border-radius: 14px; padding: 12px 10px;
}
window.interstellar button.chip label { font-weight: 700; }
window.interstellar button.chip:hover {
    background-image: linear-gradient(135deg, rgba(139,92,246,0.35), rgba(217,70,239,0.2));
    border-color: rgba(167,139,250,0.6);
}
window.interstellar button.big-install { padding: 12px 26px; }
window.interstellar button.big-install label { font-size: 15px; }
.repo-card { padding: 18px 20px; }

/* ---------- cards ---------- */
.card {
    background-color: @is_card; border-radius: 16px; border: 1px solid @is_border; padding: 16px;
}
.card-title { font-size: 15px; font-weight: 800; }
.big-title { font-size: 20px; font-weight: 900; }
.danger-card { border-color: rgba(248,113,113,0.35); }

/* ---------- drop zone ---------- */
.dropzone {
    border: 2px dashed rgba(167,139,250,0.45); border-radius: 22px;
    background-color: rgba(139,92,246,0.06);
    transition: all 150ms ease-out;
}
.dropzone:hover, .dropzone.drag-over {
    background-color: rgba(139,92,246,0.15); border-color: @is_pink;
}
.drop-title { font-size: 20px; font-weight: 800; }

/* ---------- buttons ---------- */
window.interstellar button, window.interstellar dialog button {
    background-image: none; background-color: rgba(167,139,250,0.10);
    border: 1px solid @is_border; border-radius: 11px; box-shadow: none; text-shadow: none;
    color: @is_text; padding: 7px 14px; min-height: 22px;
    transition: all 120ms ease-out;
}
window.interstellar button label { color: @is_text; font-weight: 600; }
window.interstellar button:hover { background-color: rgba(167,139,250,0.20); }
window.interstellar button:active { background-color: rgba(167,139,250,0.28); }
window.interstellar button:disabled { opacity: 0.4; }
window.interstellar button.primary {
    background-image: linear-gradient(90deg, #7c3aed, #a855f7 60%, #d946ef);
    border: none; padding: 8px 20px;
    box-shadow: 0 4px 18px rgba(139,92,246,0.45);
}
window.interstellar button.primary label, window.interstellar button.primary image { color: #fff; font-weight: 800; }
window.interstellar button.primary:hover {
    background-image: linear-gradient(90deg, #8b5cf6, #b875f8 60%, #e879f9);
}
window.interstellar button.danger { background-color: rgba(248,113,113,0.14); border-color: rgba(248,113,113,0.35); }
window.interstellar button.danger label { color: #fecaca; }
window.interstellar button.danger:hover { background-color: rgba(248,113,113,0.26); }
window.interstellar button.flat-icon { background-color: transparent; border-color: transparent; padding: 6px; }
window.interstellar button.flat-icon:hover { background-color: rgba(167,139,250,0.14); }

/* ---------- entries / combos ---------- */
window.interstellar entry {
    background-image: none; background-color: @is_surface; color: @is_text;
    border: 1px solid rgba(167,139,250,0.22); border-radius: 12px;
    min-height: 40px; padding: 0 12px; box-shadow: none; caret-color: @is_accent_hi;
}
window.interstellar entry:focus { border-color: @is_accent; box-shadow: 0 0 0 3px rgba(139,92,246,0.25); }
window.interstellar entry image { color: @is_accent_hi; }
window.interstellar combobox button { min-height: 32px; }

/* ---------- lists of cards ---------- */
window.interstellar list.cards { background-color: transparent; }
window.interstellar list.cards row {
    background-color: @is_card; border-radius: 14px; margin: 0 0 8px 0;
    border: 1px solid @is_border; padding: 0; outline: none;
    transition: all 120ms ease-out;
}
window.interstellar list.cards row:hover { background-color: @is_card_hover; }
window.interstellar list.cards row:selected {
    background-image: linear-gradient(90deg, rgba(139,92,246,0.30), rgba(217,70,239,0.10));
    border-color: rgba(167,139,250,0.65);
}
window.interstellar list.cards row:selected label { color: #fff; }
.row-title { font-weight: 800; font-size: 14px; }
.row-sub { color: @is_dim; font-size: 12px; }
window.interstellar list.cards row.other-system { opacity: 0.55; }
.kind-badge {
    background-image: linear-gradient(135deg, rgba(139,92,246,0.35), rgba(217,70,239,0.25));
    border-radius: 12px; padding: 8px;
}
.kind-badge image { color: #fff; }

/* ---------- pills ---------- */
.pill {
    border-radius: 99px; padding: 2px 10px; font-size: 11px; font-weight: 800;
    background-color: rgba(167,139,250,0.14); color: @is_accent_hi;
}
.pill.best { background-color: rgba(74,222,128,0.15); color: @is_good; }
.pill.update { background-image: linear-gradient(90deg, rgba(139,92,246,0.4), rgba(217,70,239,0.35)); color: #fff; }
.pill.warn { background-color: rgba(251,191,36,0.15); color: @is_warn; }

/* ---------- tree view (archive contents) ---------- */
window.interstellar treeview.view {
    background-color: @is_card; color: @is_text; border-radius: 14px;
}
window.interstellar treeview.view:selected { background-color: rgba(139,92,246,0.45); color: #fff; }
window.interstellar treeview.view header button {
    background-color: @is_surface; border: none; border-bottom: 1px solid @is_border; border-radius: 0;
    color: @is_dim; font-weight: 700; padding: 6px 10px;
}
window.interstellar scrolledwindow.card-scroll {
    border-radius: 16px; border: 1px solid @is_border; background-color: @is_card;
}
window.interstellar scrolledwindow undershoot, window.interstellar scrolledwindow overshoot {
    background: none;
}
window.interstellar scrollbar { background-color: transparent; border: none; }
window.interstellar scrollbar slider { background-color: rgba(167,139,250,0.35); border-radius: 99px; min-width: 6px; min-height: 6px; }

/* ---------- switches ---------- */
window.interstellar switch {
    background-image: none; background-color: rgba(167,139,250,0.18);
    border: none; border-radius: 99px;
}
window.interstellar switch:checked { background-image: linear-gradient(90deg, #7c3aed, #d946ef); }
window.interstellar switch slider { background-color: #fff; border: none; border-radius: 99px; box-shadow: none; }

/* ---------- status bar ---------- */
.statusbar {
    background-color: @is_surface; border-top: 1px solid @is_border; padding: 8px 14px;
}
.statusbar label { color: @is_dim; }
window.interstellar progressbar trough {
    min-height: 6px; border-radius: 99px; background-color: rgba(167,139,250,0.14); border: none;
}
window.interstellar progressbar progress {
    min-height: 6px; border-radius: 99px; border: none;
    background-image: linear-gradient(90deg, #7c3aed, #d946ef);
}
window.interstellar progressbar text { color: @is_dim; font-size: 11px; }
.log-view, .log-view text {
    background-color: #0a0816; color: #c4b5fd; font-family: monospace; font-size: 11px;
}
.log-box { border-top: 1px solid @is_border; }

/* ---------- toast ---------- */
.toast {
    background-image: linear-gradient(90deg, #2e1f66, #3b1f6e);
    border: 1px solid rgba(167,139,250,0.55); border-radius: 14px; padding: 10px 12px 10px 18px;
    box-shadow: 0 10px 30px rgba(0,0,0,0.5);
}
.toast label { color: #fff; font-weight: 700; }

/* ---------- dialogs ---------- */
messagedialog.background, dialog.background { background-color: @is_card; }
messagedialog .titlebar, dialog headerbar { background-color: @is_card; border: none; box-shadow: none; }
"""
