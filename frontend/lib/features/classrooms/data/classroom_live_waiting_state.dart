library;

import 'package:equatable/equatable.dart';

class ClassroomDeliveredTextBundle {
  const ClassroomDeliveredTextBundle(this._texts);

  final Map<String, String> _texts;

  static const ClassroomDeliveredTextBundle empty = ClassroomDeliveredTextBundle(
    <String, String>{},
  );

  String? textOrNull(String textId) => _texts[textId];

  bool get isEmpty => _texts.isEmpty;

  static ClassroomDeliveredTextBundle parse(Object? raw, String bundleId) {
    if (raw is! List) return empty;
    for (final entry in raw) {
      if (entry is! Map) continue;
      if (entry['bundle_id'] != bundleId) continue;
      final texts = entry['texts'];
      if (texts is! Map) continue;
      final resolved = <String, String>{};
      texts.forEach((key, value) {
        if (key is String && value is String) resolved[key] = value;
      });
      return ClassroomDeliveredTextBundle(resolved);
    }
    return empty;
  }
}

class ClassroomLiveWaitingStateTextIds {
  const ClassroomLiveWaitingStateTextIds._();

  static const String bundleId = 'live_lesson_admission.learner_waiting_state.v1';
  static const String eyebrow =
      'live_lesson_admission.learner_waiting_state.eyebrow';
  static const String title =
      'live_lesson_admission.learner_waiting_state.title';
  static const String body = 'live_lesson_admission.learner_waiting_state.body';
}

class ClassroomLiveWaitingState extends Equatable {
  const ClassroomLiveWaitingState({required this.state, required this.text});

  static const ClassroomLiveWaitingState inactive = ClassroomLiveWaitingState(
    state: 'inactive',
    text: ClassroomDeliveredTextBundle.empty,
  );

  factory ClassroomLiveWaitingState.fromJson(Map<String, dynamic> json) {
    final state = json['state'];
    return ClassroomLiveWaitingState(
      state: state is String && state.trim().isNotEmpty
          ? state.trim()
          : 'inactive',
      text: ClassroomDeliveredTextBundle.parse(
        json['text_bundles'],
        ClassroomLiveWaitingStateTextIds.bundleId,
      ),
    );
  }

  final String state;
  final ClassroomDeliveredTextBundle text;

  bool get hasStatement => state == 'waiting' && !text.isEmpty;

  @override
  List<Object?> get props => [state, text.isEmpty];
}

class ClassroomLivePreliveWindowTextIds {
  const ClassroomLivePreliveWindowTextIds._();

  static const String bundleId =
      'live_lesson_admission.learner_prelive_window.v1';
  static const String eyebrow =
      'live_lesson_admission.learner_prelive_window.eyebrow';
  static const String title =
      'live_lesson_admission.learner_prelive_window.title';
  static const String body =
      'live_lesson_admission.learner_prelive_window.body';
}

class ClassroomLivePreliveWindow extends Equatable {
  const ClassroomLivePreliveWindow({required this.state, required this.text});

  static const ClassroomLivePreliveWindow inactive =
      ClassroomLivePreliveWindow(
        state: 'inactive',
        text: ClassroomDeliveredTextBundle.empty,
      );

  factory ClassroomLivePreliveWindow.fromJson(Map<String, dynamic> json) {
    final state = json['state'];
    return ClassroomLivePreliveWindow(
      state: state is String && state.trim().isNotEmpty
          ? state.trim()
          : 'inactive',
      text: ClassroomDeliveredTextBundle.parse(
        json['text_bundles'],
        ClassroomLivePreliveWindowTextIds.bundleId,
      ),
    );
  }

  final String state;
  final ClassroomDeliveredTextBundle text;

  bool get hasStatement => state == 'waiting' && !text.isEmpty;

  @override
  List<Object?> get props => [state, text.isEmpty];
}

class ClassroomGatheringCountdownTextIds {
  const ClassroomGatheringCountdownTextIds._();

  static const String bundleId = 'classroom_gathering_countdown.v1';
  static const String label = 'classroom_gathering_countdown.label';
  static const String due = 'classroom_gathering_countdown.due';
}

class ClassroomGatheringCountdown extends Equatable {
  const ClassroomGatheringCountdown({
    required this.mode,
    required this.targetAt,
    required this.text,
  });

  static const ClassroomGatheringCountdown none = ClassroomGatheringCountdown(
    mode: 'none',
    targetAt: null,
    text: ClassroomDeliveredTextBundle.empty,
  );

  factory ClassroomGatheringCountdown.fromJson(Map<String, dynamic> json) {
    final mode = json['mode'];
    final rawTarget = json['target_at'];
    return ClassroomGatheringCountdown(
      mode: mode is String && mode.trim().isNotEmpty ? mode.trim() : 'none',
      targetAt: rawTarget is String ? DateTime.tryParse(rawTarget) : null,
      text: ClassroomDeliveredTextBundle.parse(
        json['text_bundles'],
        ClassroomGatheringCountdownTextIds.bundleId,
      ),
    );
  }

  final String mode;
  final DateTime? targetAt;
  final ClassroomDeliveredTextBundle text;

  bool get isActive =>
      (mode == 'until_starts' && targetAt != null && !text.isEmpty) ||
      (mode == 'due' && !text.isEmpty);

  @override
  List<Object?> get props => [mode, targetAt, text.isEmpty];
}
