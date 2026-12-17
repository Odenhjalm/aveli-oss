abstract interface class LearningTimelineStableValue {
  String get value;
}

enum LearningTimelineLifecycle implements LearningTimelineStableValue {
  draft('draft'),
  published('published'),
  archived('archived');

  const LearningTimelineLifecycle(this.value);

  @override
  final String value;

  static LearningTimelineLifecycle? fromValue(String value) =>
      _fromValue(values, value);
}

enum LearningTimelineOwnerType implements LearningTimelineStableValue {
  course('course'),
  courseFamily('courseFamily'),
  journey('journey'),
  template('template');

  const LearningTimelineOwnerType(this.value);

  @override
  final String value;

  static LearningTimelineOwnerType? fromValue(String value) =>
      _fromValue(values, value);
}

enum LearningNodeKind implements LearningTimelineStableValue {
  lesson('lesson'),
  exercise('exercise'),
  meditation('meditation'),
  reflection('reflection'),
  journal('journal'),
  quiz('quiz'),
  audio('audio'),
  video('video'),
  reading('reading'),
  assignment('assignment'),
  liveEvent('liveEvent'),
  reminder('reminder'),
  practice('practice'),
  customAction('customAction');

  const LearningNodeKind(this.value);

  @override
  final String value;

  static LearningNodeKind? fromValue(String value) => _fromValue(values, value);
}

enum LearningRelationshipType implements LearningTimelineStableValue {
  parentGroup('parentGroup'),
  requiresCompletionOf('requiresCompletionOf'),
  unlocksAfter('unlocksAfter'),
  follows('follows');

  const LearningRelationshipType(this.value);

  @override
  final String value;

  static LearningRelationshipType? fromValue(String value) =>
      _fromValue(values, value);
}

enum LearningRuleKind implements LearningTimelineStableValue {
  availability('availability'),
  completion('completion'),
  progression('progression'),
  visibility('visibility'),
  schedule('schedule'),
  reminder('reminder'),
  repeatability('repeatability'),
  expiry('expiry');

  const LearningRuleKind(this.value);

  @override
  final String value;

  static LearningRuleKind? fromValue(String value) => _fromValue(values, value);
}

enum LearningRuleTargetType implements LearningTimelineStableValue {
  timeline('timeline'),
  node('node'),
  relationship('relationship');

  const LearningRuleTargetType(this.value);

  @override
  final String value;

  static LearningRuleTargetType? fromValue(String value) =>
      _fromValue(values, value);
}

enum LearningRuleComposition implements LearningTimelineStableValue {
  all('all'),
  any('any'),
  threshold('threshold'),
  ordered('ordered');

  const LearningRuleComposition(this.value);

  @override
  final String value;

  static LearningRuleComposition? fromValue(String value) =>
      _fromValue(values, value);
}

enum LearningTimelineValidationSeverity implements LearningTimelineStableValue {
  error('error'),
  warning('warning'),
  info('info');

  const LearningTimelineValidationSeverity(this.value);

  @override
  final String value;

  static LearningTimelineValidationSeverity? fromValue(String value) =>
      _fromValue(values, value);
}

T? _fromValue<T extends LearningTimelineStableValue>(
  Iterable<T> values,
  String value,
) {
  for (final candidate in values) {
    if (candidate.value == value) return candidate;
  }
  return null;
}
