import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/data/automatic_mask_owner_trial_repository.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';

final class AutomaticMaskTrialSelectionStore {
  AutomaticMaskTrialSelection? current;
}

Future<void> rebindAutomaticMaskTrial({
  required AutomaticMaskTrialSelection? selection,
  required AutomaticMaskTrialSelectionStore store,
  required bool Function() isCurrent,
  required Future<void> Function() release,
  required Future<void> Function() restore,
}) async {
  if (!isCurrent()) throw StateError('owner_trial_superseded');
  await release();
  if (!isCurrent() || (selection != null && !selection.isCurrent())) {
    throw StateError('owner_trial_superseded');
  }
  store.current = selection;
  await restore();
}

@immutable
final class AutomaticMaskOwnerTrialState {
  const AutomaticMaskOwnerTrialState({
    this.surface,
    this.busy = false,
    this.selected = false,
    this.message,
  });
  final AutomaticMaskOwnerTrialSurface? surface;
  final bool busy;
  final bool selected;
  final String? message;
  bool get visible => surface?.available == true || selected;
}

class AutomaticMaskOwnerTrialController
    extends StateNotifier<AutomaticMaskOwnerTrialState> {
  AutomaticMaskOwnerTrialController({
    required this.classroomId,
    required this.fetch,
    required this.ensureWarning,
    required this.ensureDiagnosticsV2,
    required this.prepare,
    required this.cancelPreparation,
    required this.revoke,
    required this.applySelection,
    required this.expireEffect,
    required this.store,
    required this.isCurrent,
    DateTime Function()? clock,
  }) : clock = clock ?? DateTime.now,
       super(const AutomaticMaskOwnerTrialState());

  final String classroomId;
  final Future<AutomaticMaskOwnerTrialSurface> Function() fetch;
  final Future<void> Function() ensureWarning;
  final Future<void> Function() ensureDiagnosticsV2;
  final Future<void> Function(AutomaticMaskTrialSelection) prepare;
  final void Function() cancelPreparation;
  final void Function() revoke;
  final Future<void> Function(
    AutomaticMaskTrialSelection?,
    bool Function() isCurrent,
  )
  applySelection;
  final Future<void> Function() expireEffect;
  final AutomaticMaskTrialSelectionStore store;
  final bool Function() isCurrent;
  final DateTime Function() clock;
  AutomaticMaskTrialSelection? _selected;
  Timer? _expiry;
  Timer? _authorityCheck;
  bool _checkingAuthority = false;
  bool _closed = false;
  int? _preparationRevision;
  bool _observedMedia = false;
  Object? _rawTrackIdentity;
  bool _cameraEnabled = false;
  bool _transportInterrupted = false;
  int _revision = 0;

  bool _valid(int revision) =>
      !_closed && mounted && isCurrent() && revision == _revision;

  Future<void> initialize() async {
    final revision = ++_revision;
    try {
      final surface = await fetch();
      if (_valid(revision)) {
        state = AutomaticMaskOwnerTrialState(surface: surface);
      }
    } catch (_) {
      /* Absent authority never exposes a selectable candidate. */
    }
  }

  Future<void> start() async {
    if (_closed || state.busy || state.selected || !isCurrent()) return;
    final revision = ++_revision;
    final previous = state.surface;
    state = AutomaticMaskOwnerTrialState(surface: previous, busy: true);
    AutomaticMaskTrialSelection? selection;
    try {
      final surface = await fetch();
      if (!_valid(revision)) return;
      selection = surface.selection;
      if (selection == null ||
          selection.classroomId != classroomId ||
          !selection.isCurrent(clock())) {
        state = AutomaticMaskOwnerTrialState(surface: surface);
        return;
      }
      if (store.current != null) throw StateError('owner_trial_camera_owned');
      state = AutomaticMaskOwnerTrialState(surface: surface, busy: true);
      await ensureWarning();
      if (!_valid(revision)) return;
      await ensureDiagnosticsV2();
      if (!_valid(revision)) return;
      _preparationRevision = revision;
      await prepare(selection);
      if (!_valid(revision)) {
        _cancelOwnedPreparation(revision);
        return;
      }
      if (!selection.isCurrent(clock())) {
        throw StateError('owner_trial_expired');
      }
      _selected = selection;
      await applySelection(
        selection,
        () => _valid(revision) && identical(_selected, selection),
      );
      if (!_valid(revision)) {
        if (identical(store.current, selection)) store.current = null;
        if (identical(_selected, selection)) {
          _selected = null;
          revoke();
        }
        return;
      }
      if (!selection.isCurrent(clock())) {
        throw StateError('owner_trial_expired');
      }
      _expiry = Timer(
        Duration(
          milliseconds: selection.expiresAtMs - clock().millisecondsSinceEpoch,
        ),
        () => unawaited(expire()),
      );
      _authorityCheck = Timer.periodic(
        const Duration(seconds: 30),
        (_) => unawaited(checkAuthority()),
      );
      state = AutomaticMaskOwnerTrialState(surface: surface, selected: true);
    } catch (_) {
      _cancelOwnedPreparation(revision);
      if (selection != null && identical(store.current, selection)) {
        store.current = null;
      }
      if (selection != null && identical(_selected, selection)) {
        revoke();
        _selected = null;
      }
      if (_valid(revision)) {
        state = AutomaticMaskOwnerTrialState(
          surface: state.surface,
          message: state.surface?.texts['failed'],
        );
      }
    }
  }

  Future<void> stop() async {
    if (_closed || state.busy || !state.selected) return;
    final revision = ++_revision;
    final surface = state.surface;
    final stoppedSelection = _selected;
    final stoppedPreparation = _preparationRevision;
    _expiry?.cancel();
    _authorityCheck?.cancel();
    state = AutomaticMaskOwnerTrialState(
      surface: surface,
      busy: true,
      selected: true,
    );
    try {
      await applySelection(null, () => _valid(revision));
      if (_valid(revision)) {
        state = AutomaticMaskOwnerTrialState(surface: surface);
      }
    } catch (_) {
      if (identical(_selected, stoppedSelection)) revoke();
      if (_valid(revision)) {
        state = AutomaticMaskOwnerTrialState(
          surface: surface,
          message: surface?.texts['failed'],
        );
      }
    } finally {
      if (identical(store.current, stoppedSelection)) store.current = null;
      if (identical(_selected, stoppedSelection)) _selected = null;
      _cancelOwnedPreparation(stoppedPreparation);
    }
  }

  Future<void> expire({bool failed = false}) async {
    final selection = _selected;
    if (_closed || selection == null) return;
    ++_revision;
    _expiry?.cancel();
    _authorityCheck?.cancel();
    _selected = null;
    if (identical(store.current, selection)) store.current = null;
    revoke();
    _cancelOwnedPreparation();
    try {
      await expireEffect();
    } catch (_) {
      /* Media owner retains cleanup. */
    }
    if (!_closed && mounted) {
      state = AutomaticMaskOwnerTrialState(
        surface: state.surface,
        message: state.surface?.texts[failed ? 'failed' : 'expired'],
      );
    }
  }

  void observeMediaContext({
    required Object? rawTrackIdentity,
    required bool cameraEnabled,
    required bool transportInterrupted,
  }) {
    final changed =
        _observedMedia &&
        ((_rawTrackIdentity != null &&
                !identical(_rawTrackIdentity, rawTrackIdentity)) ||
            (_cameraEnabled && !cameraEnabled) ||
            (!_transportInterrupted && transportInterrupted));
    _observedMedia = true;
    _rawTrackIdentity = rawTrackIdentity;
    _cameraEnabled = cameraEnabled;
    _transportInterrupted = transportInterrupted;
    if (changed) _endForMediaChange();
  }

  void observeProcessingStopped() {
    if (!state.busy && state.selected) _endForMediaChange();
  }

  void _endForMediaChange() {
    if (_closed) return;
    if (_selected != null) {
      unawaited(expire()); // Clears the factory choice before its first await.
    } else if (state.busy) {
      ++_revision;
      _cancelOwnedPreparation();
      state = AutomaticMaskOwnerTrialState(
        surface: state.surface,
        message: state.surface?.texts['expired'],
      );
    }
  }

  Future<void> checkAuthority() async {
    final selection = _selected;
    if (_closed || selection == null || _checkingAuthority) return;
    if (!isCurrent() || !selection.isCurrent(clock())) {
      await expire();
      return;
    }
    _checkingAuthority = true;
    try {
      final surface = await fetch();
      if (_closed || !identical(_selected, selection)) return;
      final current = surface.selection;
      if (!isCurrent() ||
          current == null ||
          current.classroomId != selection.classroomId ||
          current.candidateVersion != selection.candidateVersion ||
          !current.isCurrent(clock())) {
        await expire();
      }
    } catch (_) {
      if (!_closed && identical(_selected, selection)) await expire();
    } finally {
      _checkingAuthority = false;
    }
  }

  void _cancelOwnedPreparation([int? revision]) {
    if (_preparationRevision == null ||
        (revision != null && revision != _preparationRevision)) {
      return;
    }
    _preparationRevision = null;
    cancelPreparation();
  }

  @override
  void dispose() {
    _closed = true;
    ++_revision;
    _expiry?.cancel();
    _authorityCheck?.cancel();
    final selection = _selected;
    _selected = null;
    if (selection != null) {
      if (identical(store.current, selection)) store.current = null;
      revoke();
      unawaited(expireEffect().catchError((Object _) {}));
    }
    _cancelOwnedPreparation();
    super.dispose();
  }
}
