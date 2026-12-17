library;

import 'package:equatable/equatable.dart';

class ClassroomLessonEndStateText {
  const ClassroomLessonEndStateText(this._texts);

  static const String bundleId = 'live_lesson_closure.learner_end_state.v1';

  final Map<String, String> _texts;

  static const ClassroomLessonEndStateText empty =
      ClassroomLessonEndStateText(<String, String>{});

  String? textOrNull(String textId) => _texts[textId];

  bool get isEmpty => _texts.isEmpty;

  static ClassroomLessonEndStateText parse(Object? raw) {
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
      return ClassroomLessonEndStateText(resolved);
    }
    return empty;
  }
}

class ClassroomLessonEndStateTextIds {
  const ClassroomLessonEndStateTextIds._();

  static const String eyebrow = 'live_lesson_closure.learner_end_state.eyebrow';
  static const String title = 'live_lesson_closure.learner_end_state.title';
  static const String body = 'live_lesson_closure.learner_end_state.body';
}

class ClassroomLessonEndState extends Equatable {
  const ClassroomLessonEndState({required this.state, required this.text});

  static const ClassroomLessonEndState inactive = ClassroomLessonEndState(
    state: 'inactive',
    text: ClassroomLessonEndStateText.empty,
  );

  factory ClassroomLessonEndState.fromJson(Map<String, dynamic> json) {
    final state = json['state'];
    return ClassroomLessonEndState(
      state: state is String && state.trim().isNotEmpty
          ? state.trim()
          : 'inactive',
      text: ClassroomLessonEndStateText.parse(json['text_bundles']),
    );
  }

  final String state;
  final ClassroomLessonEndStateText text;

  bool get hasStatement => state == 'ended' && !text.isEmpty;

  @override
  List<Object?> get props => [state, text.isEmpty];
}
