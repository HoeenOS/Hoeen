// The Dynamic Island: while music plays or a timer runs, the top bar's clock island turns black and grows,
// with the cover or a timer symbol on the left and moving bars or the time left on the right. A click on
// either side opens a card below with the controls. It also tells, for a moment, of files coming in over Air Share
// (with their progress, and a question to answer), of a device that starts charging or runs low, and of headphones
// that connect (a card with their left, right and case batteries, as an iPhone shows them).

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Graphene from 'gi://Graphene';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {AirShareActivity, HeadphonesActivity, LOW_BATTERY, PowerActivity} from './activities.js';
import {loadCover} from './cover.js';
import {formatDuration} from './widgets.js';

const GROW_MSEC = 350;
// a paused song stays in the island for a while, so it can be started again from there
const PAUSED_KEEP_SECONDS = 15;
const CLOSE_DELAY_MSEC = 1200;
// each bar swings at its own pace, so together they look like a level meter
const BAR_PERIODS_MSEC = [430, 310, 520, 370];
const BAR_WIDTH = 3;
const BAR_GAP = 2;
const BAR_REST = 0.35;
// how long a notice stays in the island
const NOTICE_SECONDS = 4;
const HEADPHONES_SECONDS = 6;
// a card opened by itself closes after this, unless the pointer is on it
const AUTO_CARD_SECONDS = 7;
// the headphones' card can be opened again by a click for a while after they connected
const HEADPHONES_CARD_KEEP_SECONDS = 60;
const IMAGE_FILE = /\.(jpe?g|png|gif|webp|heic|tiff?)$/i;

function chargingIcon(level) {
    return `battery-level-${Math.min(100, Math.round(level / 10) * 10)}-charging-symbolic`;
}

function percentText(level) {
    return _('%d %%').format(Math.round(level));
}

// "Photo.jpg", "3 files"
function filesText(transfer) {
    if (transfer.url || transfer.text)
        return _('a link');
    if (transfer.files.length === 1)
        return transfer.files[0];
    return _('%d files').format(transfer.files.length);
}

function iconButton(iconName, styleClass, accessibleName, callback) {
    const button = new St.Button({
        style_class: `hoeen-island-button ${styleClass}`,
        child: new St.Icon({icon_name: iconName}),
        accessible_name: accessibleName,
        can_focus: true,
    });
    button.connect('clicked', callback);
    return button;
}

// a side of the island that slides open and shut
class Side {
    constructor(styleClass, onClick) {
        this.content = new St.Widget({layout_manager: new Clutter.BinLayout(), y_align: Clutter.ActorAlign.CENTER});
        this.button = new St.Button({
            style_class: `hoeen-island-side ${styleClass}`,
            child: this.content,
            clip_to_allocation: true,
            visible: false,
            width: 0,
            y_expand: true,
        });
        this.button.connect('clicked', onClick);
        this.shown = false;
    }

    show() {
        if (this.shown)
            return;
        this.shown = true;
        this.button.remove_all_transitions();
        this.button.show();
        const [, natural] = this.content.get_preferred_width(-1);
        const padding = this.button.get_theme_node().get_horizontal_padding();
        this.button.ease({width: natural + padding, duration: GROW_MSEC, mode: Clutter.AnimationMode.EASE_OUT_BACK});
    }

    hide() {
        if (!this.shown)
            return;
        this.shown = false;
        this.button.remove_all_transitions();
        this.button.ease({
            width: 0,
            duration: GROW_MSEC * 0.7,
            mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            onComplete: () => {
                if (!this.shown)
                    this.button.hide();
            },
        });
    }

    // a new width for new content while shown
    resize() {
        if (!this.shown)
            return;
        const [, natural] = this.content.get_preferred_width(-1);
        const padding = this.button.get_theme_node().get_horizontal_padding();
        this.button.ease({width: natural + padding, duration: 200, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }
}

export class DynamicIsland {
    constructor(models) {
        this._music = models.music;
        this._timer = models.timer;
        this._center = Main.panel._centerBox;
        this._coverUrl = null;
        this._coverCancellable = null;
        this._pausedSince = 0;
        this._keepId = 0;
        this._closeId = 0;
        this._barsWanted = false;
        this._barsMoving = false;
        this._holdingPosition = false;
        this._barsTimeline = null;
        this._ongoing = null;        // a transfer coming in: in the island until it ends
        this._notice = null;         // a short notice: for a few seconds, over everything else
        this._noticeId = 0;
        this._autoCloseId = 0;
        this._transfer = null;       // the transfer the card shows
        this._cardFocus = null;      // a card opened by itself shows only what it opened for
        this._headphones = null;     // {device, batteries, until}

        // compact: in the clock island
        this._leading = new Side('hoeen-island-leading', () => this._toggleCard());
        this._trailing = new Side('hoeen-island-trailing', () => this._toggleCard());

        this._smallCover = new St.Bin({style_class: 'hoeen-island-cover'});
        this._timerIcon = new St.Icon({icon_name: 'alarm-symbolic', style_class: 'hoeen-island-timer-icon'});
        this._noticeIcon = new St.Icon({style_class: 'hoeen-island-notice-icon', y_align: Clutter.ActorAlign.CENTER});
        this._noticeThumb = new St.Bin({style_class: 'hoeen-island-cover', y_align: Clutter.ActorAlign.CENTER});
        this._leading.content.add_child(this._smallCover);
        this._leading.content.add_child(this._timerIcon);
        this._leading.content.add_child(this._noticeIcon);
        this._leading.content.add_child(this._noticeThumb);

        // the bars are drawn, with round ends that stay round however far a bar swings (a scaled widget would
        // squash them)
        this._bars = new St.DrawingArea({style_class: 'hoeen-island-bars', y_align: Clutter.ActorAlign.CENTER});
        this._bars.connect('repaint', area => this._drawBars(area));
        this._countdown = new St.Label({style_class: 'hoeen-island-countdown', y_align: Clutter.ActorAlign.CENTER});
        this._noticeBox = new St.BoxLayout({style_class: 'hoeen-island-notice', y_align: Clutter.ActorAlign.CENTER});
        this._noticeBadge = new St.Icon({style_class: 'hoeen-island-notice-badge', y_align: Clutter.ActorAlign.CENTER});
        this._noticeLabel = new St.Label({style_class: 'hoeen-island-notice-label', y_align: Clutter.ActorAlign.CENTER});
        this._noticeLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        this._noticeBox.add_child(this._noticeBadge);
        this._noticeBox.add_child(this._noticeLabel);
        this._trailing.content.add_child(this._bars);
        this._trailing.content.add_child(this._countdown);
        this._trailing.content.add_child(this._noticeBox);
        // the bars only move where they can be seen: not on the lock screen, nor while the top bar is slid away
        this._bars.connect('notify::mapped', () => this._syncBars());
        Main.panel.connectObject('notify::translation-y', () => this._syncBars(), this);

        this._center.insert_child_at_index(this._leading.button, 0);
        this._center.add_child(this._trailing.button);

        this._buildCard();

        this._music.connectObject('changed', () => this._update(), 'position-changed', () => this._updateProgress(), this);
        this._timer.connectObject('changed', () => this._update(), this);

        this._airshare = new AirShareActivity();
        this._airshare.connectObject('transfer', (o, transfer) => this._onTransfer(transfer), this);
        this._power = new PowerActivity();
        this._power.connectObject(
            'charging', (o, device) => this._showNotice({
                icon: device.icon, badge: chargingIcon(device.percentage), text: percentText(device.percentage),
                style: 'charging',
            }, NOTICE_SECONDS),
            'low', (o, device) => this._showNotice({
                icon: device.icon, badge: 'battery-level-10-symbolic',
                text: `${device.name} · ${percentText(device.percentage)}`, style: 'low',
            }, NOTICE_SECONDS),
            this);
        this._headphonesActivity = new HeadphonesActivity();
        this._headphonesActivity.connectObject(
            'connected', (o, device) => this._onHeadphones(device),
            'batteries', () => this._refreshHeadphones(),
            this);
        Main.overview.connectObject('showing', () => this._closeCard(), this);
        // the shell destroys its actors when it shuts down, without disabling extensions first
        for (const actor of [this._card, this._leading.button, this._trailing.button])
            actor.connect('destroy', () => this._detach());
        this._update();
    }

    _detach() {
        this._barsWanted = this._barsMoving = false;
        this._barsTimeline?.stop();
        this._barsTimeline = null;
        this._cancelClose();
        for (const id of [this._noticeId, this._autoCloseId]) {
            if (id)
                GLib.Source.remove(id);
        }
        this._noticeId = this._autoCloseId = 0;
        for (const activity of [this._airshare, this._power, this._headphonesActivity]) {
            activity?.disconnectObject(this);
            activity?.destroy();
        }
        this._airshare = this._power = this._headphonesActivity = null;
        if (this._keepId) {
            GLib.Source.remove(this._keepId);
            this._keepId = 0;
        }
        this._holdPosition(false);
        this._coverCancellable?.cancel();
        this._music?.disconnectObject(this);
        this._timer?.disconnectObject(this);
        Main.overview.disconnectObject(this);
        Main.panel.disconnectObject(this);
    }

    /* ---------- the expanded card ---------- */

    _buildCard() {
        this._card = new St.BoxLayout({
            style_class: 'hoeen-island-card',
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
            visible: false,
            pivot_point: new Graphene.Point({x: 0.5, y: 0}),
        });

        // music
        this._musicSection = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-island-music'});
        const top = new St.BoxLayout({style_class: 'hoeen-island-music-top'});
        this._cardCover = new St.Bin({style_class: 'hoeen-island-card-cover',
            child: new St.Icon({icon_name: 'audio-x-generic-symbolic', style_class: 'hoeen-island-card-cover-icon'})});
        const texts = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._cardTitle = new St.Label({style_class: 'hoeen-island-title'});
        this._cardArtist = new St.Label({style_class: 'hoeen-island-artist'});
        for (const text of [this._cardTitle, this._cardArtist]) {
            text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            texts.add_child(text);
        }
        this._cardBars = new St.Icon({icon_name: 'audio-x-generic-symbolic', style_class: 'hoeen-island-app-icon', y_align: Clutter.ActorAlign.START});
        top.add_child(this._cardCover);
        top.add_child(texts);
        top.add_child(this._cardBars);

        const progress = new St.BoxLayout({style_class: 'hoeen-island-progress'});
        this._elapsed = new St.Label({style_class: 'hoeen-island-time', y_align: Clutter.ActorAlign.CENTER});
        this._track = new St.Widget({style_class: 'hoeen-island-track', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._fill = new St.Widget({style_class: 'hoeen-island-fill'});
        this._track.add_child(this._fill);
        this._track.connect('notify::allocation', () => this._updateProgress());
        this._remaining = new St.Label({style_class: 'hoeen-island-time', y_align: Clutter.ActorAlign.CENTER});
        progress.add_child(this._elapsed);
        progress.add_child(this._track);
        progress.add_child(this._remaining);

        const controls = new St.BoxLayout({style_class: 'hoeen-island-controls', x_align: Clutter.ActorAlign.CENTER});
        this._previous = iconButton('media-skip-backward-symbolic', '', _('Previous'), () => this._music.previous());
        this._playPause = iconButton('media-playback-pause-symbolic', 'hoeen-island-play', _('Pause'), () => this._music.playPause());
        this._next = iconButton('media-skip-forward-symbolic', '', _('Next'), () => this._music.next());
        controls.add_child(this._previous);
        controls.add_child(this._playPause);
        controls.add_child(this._next);

        this._musicSection.add_child(top);
        this._musicSection.add_child(progress);
        this._musicSection.add_child(controls);

        // timer
        this._timerSection = new St.BoxLayout({style_class: 'hoeen-island-timer'});
        const timerIcon = new St.Icon({icon_name: 'alarm-symbolic', style_class: 'hoeen-island-card-timer-icon', y_align: Clutter.ActorAlign.CENTER});
        const timerTexts = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._timerLabel = new St.Label({style_class: 'hoeen-island-timer-label', text: _('Timer')});
        this._timerTime = new St.Label({style_class: 'hoeen-island-timer-time'});
        timerTexts.add_child(this._timerLabel);
        timerTexts.add_child(this._timerTime);
        this._timerMore = iconButton('list-add-symbolic', '', _('One More Minute'), () => this._timer.adjust(60));
        this._timerPause = iconButton('media-playback-pause-symbolic', 'hoeen-island-timer-pause', _('Pause'), () => {
            if (this._timer.state === 'running')
                this._timer.pause();
            else if (this._timer.state === 'paused')
                this._timer.start();
            else
                this._timer.reset();
        });
        this._timerStop = iconButton('window-close-symbolic', 'hoeen-island-timer-stop', _('Stop'), () => this._timer.reset());
        this._timerSection.add_child(timerIcon);
        this._timerSection.add_child(timerTexts);
        this._timerSection.add_child(this._timerMore);
        this._timerSection.add_child(this._timerPause);
        this._timerSection.add_child(this._timerStop);

        // a transfer coming in: who sends what, how far it got, and the question to answer
        this._transferSection = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-island-transfer'});
        const transferTop = new St.BoxLayout({style_class: 'hoeen-island-transfer-top'});
        this._transferIcon = new St.Icon({icon_name: 'hoeen-airshare-symbolic', style_class: 'hoeen-island-transfer-icon', y_align: Clutter.ActorAlign.CENTER});
        const transferTexts = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._transferTitle = new St.Label({style_class: 'hoeen-island-title'});
        this._transferSubtitle = new St.Label({style_class: 'hoeen-island-artist'});
        for (const text of [this._transferTitle, this._transferSubtitle]) {
            text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            transferTexts.add_child(text);
        }
        transferTop.add_child(this._transferIcon);
        transferTop.add_child(transferTexts);
        this._transferTrack = new St.Widget({style_class: 'hoeen-island-track', x_expand: true});
        this._transferFill = new St.Widget({style_class: 'hoeen-island-fill'});
        this._transferTrack.add_child(this._transferFill);
        this._transferTrack.connect('notify::allocation', () => this._updateTransferProgress());
        this._transferButtons = new St.BoxLayout({style_class: 'hoeen-island-answer', x_align: Clutter.ActorAlign.END});
        const decline = new St.Button({style_class: 'hoeen-island-pill', label: _('Decline'), can_focus: true});
        decline.connect('clicked', () => this._answer(false));
        const accept = new St.Button({style_class: 'hoeen-island-pill hoeen-island-pill-accept', label: _('Accept'), can_focus: true});
        accept.connect('clicked', () => this._answer(true));
        this._transferButtons.add_child(decline);
        this._transferButtons.add_child(accept);
        this._transferSection.add_child(transferTop);
        this._transferSection.add_child(this._transferTrack);
        this._transferSection.add_child(this._transferButtons);

        // headphones that connected: left, right and case (or the one level Bluetooth tells)
        this._headphonesSection = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-island-headphones'});
        const headphonesTop = new St.BoxLayout({style_class: 'hoeen-island-transfer-top'});
        this._headphonesIcon = new St.Icon({style_class: 'hoeen-island-headphones-icon', y_align: Clutter.ActorAlign.CENTER});
        this._headphonesName = new St.Label({style_class: 'hoeen-island-title', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        this._headphonesName.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        headphonesTop.add_child(this._headphonesIcon);
        headphonesTop.add_child(this._headphonesName);
        this._headphonesParts = new St.BoxLayout({style_class: 'hoeen-island-parts', x_expand: true});
        this._partWidgets = {};
        for (const [key, label] of [['left', _('Left')], ['right', _('Right')], ['case', _('Case')], ['single', _('Battery')]]) {
            const box = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-island-part', x_expand: true});
            const value = new St.Label({style_class: 'hoeen-island-part-value', x_align: Clutter.ActorAlign.CENTER});
            const track = new St.Widget({style_class: 'hoeen-island-part-track', x_align: Clutter.ActorAlign.CENTER});
            const fill = new St.Widget({style_class: 'hoeen-island-part-fill'});
            track.add_child(fill);
            const name = new St.Label({style_class: 'hoeen-island-part-name', text: label, x_align: Clutter.ActorAlign.CENTER});
            box.add_child(value);
            box.add_child(track);
            box.add_child(name);
            this._headphonesParts.add_child(box);
            this._partWidgets[key] = {box, value, track, fill};
        }
        this._headphonesWaiting = new St.Label({style_class: 'hoeen-island-artist', text: _('Reading the batteries…')});
        this._headphonesSection.add_child(headphonesTop);
        this._headphonesSection.add_child(this._headphonesParts);
        this._headphonesSection.add_child(this._headphonesWaiting);

        this._card.add_child(this._transferSection);
        this._card.add_child(this._headphonesSection);
        this._card.add_child(this._musicSection);
        this._card.add_child(this._timerSection);
        Main.layoutManager.addTopChrome(this._card);

        // the card closes a moment after the pointer left it and the island
        for (const actor of [this._card, this._leading.button, this._trailing.button]) {
            actor.connect('enter-event', () => {
                this._cancelClose();
                this._cancelAutoClose();
            });
            actor.connect('leave-event', () => this._scheduleClose());
        }
    }

    _toggleCard() {
        if (this._card.visible && this._card.opacity > 0) {
            this._closeCard();
        } else {
            this._cardFocus = null;
            this._openCard();
        }
    }

    _openCard() {
        this._cancelClose();
        this._updateCard();
        const [x] = this._center.get_transformed_position();
        const [, cardWidth] = this._card.get_preferred_width(-1);
        const panelBottom = Main.panel.get_transformed_position()[1] + Main.panel.height;
        this._card.set_position(Math.round(x + this._center.width / 2 - cardWidth / 2), Math.round(panelBottom + 8));
        this._card.remove_all_transitions();
        this._card.show();
        this._card.set({opacity: 0, scale_x: 0.85, scale_y: 0.6});
        this._card.ease({opacity: 255, scale_x: 1, scale_y: 1, duration: 380, mode: Clutter.AnimationMode.EASE_OUT_BACK});
        this._holdPosition(true);
    }

    // opened by itself (headphones connected, a question to answer): closes again by itself
    _openCardForAWhile(focus) {
        this._cardFocus = focus;
        if (!this._card.visible || this._card.opacity === 0)
            this._openCard();
        else
            this._updateCard();
        this._cancelAutoClose();
        this._autoCloseId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, AUTO_CARD_SECONDS, () => {
            this._autoCloseId = 0;
            this._closeCard();
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancelAutoClose() {
        if (this._autoCloseId) {
            GLib.Source.remove(this._autoCloseId);
            this._autoCloseId = 0;
        }
    }

    _closeCard() {
        this._cancelClose();
        this._cancelAutoClose();
        if (!this._card?.visible)
            return;
        this._holdPosition(false);
        this._card.remove_all_transitions();
        this._card.ease({
            opacity: 0,
            scale_x: 0.9,
            scale_y: 0.7,
            duration: 200,
            mode: Clutter.AnimationMode.EASE_IN_QUAD,
            onComplete: () => this._card?.hide(),
        });
    }

    _scheduleClose() {
        if (!this._card.visible || this._closeId)
            return;
        this._closeId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, CLOSE_DELAY_MSEC, () => {
            this._closeId = 0;
            this._closeCard();
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancelClose() {
        if (this._closeId) {
            GLib.Source.remove(this._closeId);
            this._closeId = 0;
        }
    }

    _holdPosition(hold) {
        if (hold === this._holdingPosition)
            return;
        this._holdingPosition = hold;
        if (hold)
            this._music.holdPosition();
        else
            this._music.releasePosition();
    }

    /* ---------- state ---------- */

    _musicShown() {
        if (!this._music.player)
            return false;
        if (this._music.playing) {
            this._pausedSince = 0;
            return true;
        }
        this._pausedSince ||= GLib.get_monotonic_time();
        return GLib.get_monotonic_time() - this._pausedSince < PAUSED_KEEP_SECONDS * 1000000;
    }

    _update() {
        const music = this._musicShown();
        const timerState = this._timer.state;
        const timer = timerState !== 'idle';
        const notice = this._notice ?? this._ongoing;

        // look again when a paused song should leave the island
        if (music && !this._music.playing && !this._keepId) {
            this._keepId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, PAUSED_KEEP_SECONDS, () => {
                this._keepId = 0;
                this._update();
                return GLib.SOURCE_REMOVE;
            });
        }

        // a notice takes both sides for its moment; music and the timer come back after it
        this._smallCover.visible = music && !notice;
        this._timerIcon.visible = !music && timer && !notice;
        this._bars.visible = music && !timer && !notice;
        this._countdown.visible = timer && !notice;
        this._countdown.text = timerState === 'finished' ? _('Done') : formatDuration(this._timer.remaining);
        this._countdown.style_class = `hoeen-island-countdown${timerState === 'finished' ? ' hoeen-island-done' : ''}`;
        this._syncNotice(notice);
        this._barsWanted = music && this._music.playing && !timer && !notice;
        this._syncBars();

        const active = music || timer || !!notice;
        if (active) {
            this._center.add_style_class_name('hoeen-island');
            this._leading.show();
            this._trailing.show();
            this._leading.resize();
            this._trailing.resize();
        } else {
            this._center.remove_style_class_name('hoeen-island');
            this._leading.hide();
            this._trailing.hide();
            this._closeCard();
        }

        this._updateCover(music ? this._music.coverUrl : '');
        if (this._card.visible)
            this._updateCard();
    }

    _syncNotice(notice) {
        this._noticeIcon.visible = !!notice && !notice.thumb;
        this._noticeThumb.visible = !!notice?.thumb;
        this._noticeBox.visible = !!notice;
        if (!notice)
            return;
        const style = notice.style ? ` hoeen-island-notice-${notice.style}` : '';
        this._noticeIcon.icon_name = notice.icon ?? 'dialog-information-symbolic';
        this._noticeIcon.style_class = `hoeen-island-notice-icon${style}`;
        this._noticeThumb.style = notice.thumb ? `background-image: url("${notice.thumb}");` : null;
        this._noticeBadge.visible = !!notice.badge;
        if (notice.badge)
            this._noticeBadge.icon_name = notice.badge;
        this._noticeBadge.style_class = `hoeen-island-notice-badge${style}`;
        this._noticeLabel.text = notice.text ?? '';
        this._noticeLabel.style_class = `hoeen-island-notice-label${style}`;
    }

    _showNotice(notice, seconds) {
        this._notice = notice;
        if (this._noticeId)
            GLib.Source.remove(this._noticeId);
        this._noticeId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._noticeId = 0;
            this._notice = null;
            this._update();
            return GLib.SOURCE_REMOVE;
        });
        this._update();
    }

    _updateCover(url) {
        if (url === this._coverUrl)
            return;
        this._coverUrl = url;
        this._coverCancellable?.cancel();
        this._coverCancellable = new Gio.Cancellable();
        this._smallCover.style = null;
        this._cardCover.style = null;
        this._cardCover.child.visible = true;
        if (!url)
            return;
        loadCover(url, this._coverCancellable).then(path => {
            if (path && this._coverUrl === url && this._smallCover) {
                const style = `background-image: url("file://${path}");`;
                this._smallCover.style = style;
                this._cardCover.style = style;
                this._cardCover.child.visible = false;
            }
        }).catch(() => {});
    }

    _updateCard() {
        const music = this._musicShown();
        const timerState = this._timer.state;

        const focus = this._cardFocus;
        this._musicSection.visible = music && !focus;
        this._cardTitle.text = this._music.title;
        this._cardArtist.text = this._music.artist;
        const app = this._music.player?.app;
        this._cardBars.gicon = app?.get_icon() ?? null;
        this._cardBars.visible = !!app;
        this._playPause.child.icon_name = this._music.playing ? 'media-playback-pause-symbolic' : 'media-playback-start-symbolic';
        this._playPause.accessible_name = this._music.playing ? _('Pause') : _('Play');
        this._previous.reactive = !!this._music.player?.canGoPrevious;
        this._next.reactive = !!this._music.player?.canGoNext;

        this._timerSection.visible = timerState !== 'idle' && !focus;
        this._timerTime.text = timerState === 'finished' ? _('Done') : formatDuration(this._timer.remaining);
        this._timerLabel.text = timerState === 'paused' ? _('Timer · Paused') : _('Timer');
        this._timerPause.child.icon_name = timerState === 'running' ? 'media-playback-pause-symbolic'
            : timerState === 'paused' ? 'media-playback-start-symbolic' : 'object-select-symbolic';
        this._timerMore.visible = timerState !== 'finished';
        this._updateProgress();

        this._updateTransferCard();
        this._updateHeadphonesCard();
        if (focus === 'transfer')
            this._headphonesSection.visible = false;
        else if (focus === 'headphones')
            this._transferSection.visible = false;
        if (!this._musicSection.visible && !this._timerSection.visible && !this._transferSection.visible &&
            !this._headphonesSection.visible)
            this._closeCard();
    }

    _updateProgress() {
        const {position, length} = this._music;
        const known = length > 0;
        this._elapsed.text = known ? formatDuration(position / 1000000) : '';
        this._remaining.text = known ? `−${formatDuration((length - position) / 1000000)}` : '';
        this._track.opacity = known ? 255 : 0;
        const width = this._track.allocation.get_width();
        this._fill.width = known && width > 0 ? Math.round(width * Math.min(1, position / length)) : 0;
    }

    /* ---------- the bars ---------- */

    // how far each bar swings at this moment: up and down between 0.3 and 1, eased like a sine
    _barLevels() {
        if (!this._barsMoving)
            return BAR_PERIODS_MSEC.map(() => BAR_REST);
        const now = GLib.get_monotonic_time() / 1000;
        return BAR_PERIODS_MSEC.map(period => {
            const phase = (now % (2 * period)) / period;
            const swing = phase <= 1 ? phase : 2 - phase;
            return 0.3 + 0.7 * (1 - Math.cos(Math.PI * swing)) / 2;
        });
    }

    _drawBars(area) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const color = area.get_theme_node().get_foreground_color();
        cr.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255, color.alpha / 255);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.setLineWidth(BAR_WIDTH);
        const count = BAR_PERIODS_MSEC.length;
        const left = (width - (count * BAR_WIDTH + (count - 1) * BAR_GAP)) / 2 + BAR_WIDTH / 2;
        this._barLevels().forEach((level, i) => {
            // a round end adds half the width at either end of the line
            const length = Math.max(0, height * level - BAR_WIDTH);
            const x = left + i * (BAR_WIDTH + BAR_GAP);
            cr.moveTo(x, (height - length) / 2);
            cr.lineTo(x, (height + length) / 2);
        });
        cr.stroke();
        cr.$dispose();
    }

    // the bars dance while music plays: a timeline of their own that only redraws them (not ease(), which would keep
    // fullscreen windows from being shown directly for as long as the music plays)
    _syncBars() {
        const moving = this._barsWanted && this._bars.mapped && Main.panel.translation_y === 0;
        if (moving === this._barsMoving)
            return;
        this._barsMoving = moving;
        if (moving) {
            if (!this._barsTimeline) {
                this._barsTimeline = new Clutter.Timeline({actor: this._bars, duration: 1000, repeat_count: -1});
                this._barsTimeline.connect('new-frame', () => this._bars.queue_repaint());
            }
            this._barsTimeline.start();
        } else {
            this._barsTimeline?.stop();
            this._bars.queue_repaint();
        }
    }

    /* ---------- Air Share ---------- */

    _onTransfer(transfer) {
        const ongoing = ['asking', 'receiving', 'progress'].includes(transfer.state);
        if (ongoing) {
            this._transfer = transfer;
            const known = transfer.size > 0 && transfer.state !== 'asking';
            this._ongoing = {
                icon: 'hoeen-airshare-symbolic',
                style: 'airshare',
                text: transfer.state === 'asking' ? transfer.sender
                    : known ? percentText(transfer.progress * 100) : _('Receiving'),
            };
            this._update();
            if (transfer.state === 'asking')
                this._openCardForAWhile('transfer');
            else if (this._card.visible)
                this._updateCard();
            return;
        }
        if (this._transfer?.id === transfer.id || !this._transfer) {
            this._transfer = null;
            this._ongoing = null;
        }
        if (transfer.state === 'done') {
            const image = transfer.paths.find(path => IMAGE_FILE.test(path));
            this._showNotice({
                thumb: image ? Gio.File.new_for_path(image).get_uri() : null,
                icon: transfer.url ? 'web-browser-symbolic' : 'object-select-symbolic',
                badge: 'object-select-symbolic',
                text: transfer.paths.length > 1 ? _('%d files').format(transfer.paths.length) : _('Received'),
                style: 'done',
            }, NOTICE_SECONDS);
        } else {
            this._showNotice({icon: 'hoeen-airshare-symbolic', text: transfer.state === 'declined' ? _('Declined')
                : _('Not received'), style: 'failed'}, NOTICE_SECONDS);
        }
        if (this._card.visible)
            this._updateCard();
    }

    _answer(accept) {
        if (this._transfer?.state === 'asking')
            this._airshare?.answer(this._transfer.id, accept);
        this._closeCard();
    }

    _updateTransferCard() {
        const transfer = this._transfer;
        this._transferSection.visible = !!transfer;
        if (!transfer)
            return;
        const asking = transfer.state === 'asking';
        this._transferTitle.text = transfer.sender || _('A nearby device');
        this._transferSubtitle.text = asking
            ? _('wants to send %s · PIN %s').format(filesText(transfer), transfer.pin)
            : _('Sending %s').format(filesText(transfer));
        this._transferButtons.visible = asking;
        this._transferTrack.visible = !asking;
        this._updateTransferProgress();
    }

    _updateTransferProgress() {
        const transfer = this._transfer;
        if (!transfer || !this._transferTrack.visible)
            return;
        const width = this._transferTrack.allocation.get_width();
        // AirDrop says nothing until it is done: a short piece of the bar then
        const fraction = transfer.size > 0 ? Math.min(1, transfer.progress) : 0.08;
        this._transferFill.width = width > 0 ? Math.round(width * fraction) : 0;
    }

    /* ---------- headphones ---------- */

    async _onHeadphones(device) {
        this._headphones = {device, batteries: null, until: GLib.get_monotonic_time() + HEADPHONES_CARD_KEEP_SECONDS * 1000000};
        this._showNotice({icon: `${device.icon}-symbolic`, text: device.name, style: 'headphones'}, HEADPHONES_SECONDS);
        this._openCardForAWhile('headphones');
        await this._refreshHeadphones();
    }

    // the batteries come a moment after connecting (the earbuds' own channel, or a scan): again on every change
    async _refreshHeadphones() {
        const headphones = this._headphones;
        if (!headphones || GLib.get_monotonic_time() > headphones.until || !this._headphonesActivity)
            return;
        const batteries = await this._headphonesActivity.batteries(headphones.device);
        if (this._headphones !== headphones)
            return;
        headphones.batteries = batteries;
        const levels = [batteries.left, batteries.right, batteries.single].filter(p => p).map(p => p.level);
        if (levels.length && this._notice?.style === 'headphones')
            this._notice.text = percentText(Math.min(...levels));
        this._update();
    }

    _updateHeadphonesCard() {
        const headphones = this._headphones;
        const shown = !!headphones && GLib.get_monotonic_time() <= headphones.until;
        this._headphonesSection.visible = shown;
        if (!shown)
            return;
        this._headphonesIcon.icon_name = `${headphones.device.icon}-symbolic`;
        this._headphonesName.text = headphones.device.name;
        const batteries = headphones.batteries ?? {};
        const any = ['left', 'right', 'case', 'single'].some(key => batteries[key]);
        for (const [key, widgets] of Object.entries(this._partWidgets)) {
            const part = batteries[key];
            // the one level Bluetooth tells only where the earbuds tell nothing of their own
            widgets.box.visible = !!part && (key !== 'single' || !batteries.left && !batteries.right);
            if (!part)
                continue;
            widgets.value.text = percentText(part.level);
            const state = part.charging ? ' hoeen-island-part-charging'
                : part.level <= LOW_BATTERY ? ' hoeen-island-part-low' : '';
            widgets.fill.style_class = `hoeen-island-part-fill${state}`;
            widgets.fill.width = Math.round(36 * part.level / 100);
        }
        this._headphonesParts.visible = any;
        this._headphonesWaiting.visible = !any;
    }

    destroy() {
        this._detach();
        this._center.remove_style_class_name('hoeen-island');
        this._leading.button.destroy();
        this._trailing.button.destroy();
        Main.layoutManager.removeChrome(this._card);
        this._card.destroy();
        this._card = null;
        this._smallCover = null;
        this._music = this._timer = this._center = null;
    }
}
