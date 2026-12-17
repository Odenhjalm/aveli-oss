enum LessonVideoDisplayOrientation {
  landscape('landscape'),
  portrait('portrait');

  const LessonVideoDisplayOrientation(this.wireValue);

  final String wireValue;

  bool get isPortrait => this == LessonVideoDisplayOrientation.portrait;

  double get aspectRatio => isPortrait ? 9 / 16 : 16 / 9;

  double? get maxShellWidth => isPortrait ? 420 : null;

  static LessonVideoDisplayOrientation fromWireValue(
    Object? value, {
    required String label,
  }) {
    if (value is! String || value.trim().isEmpty) {
      throw StateError(
        '$label field "display_orientation" must be a non-empty string',
      );
    }
    return switch (value.trim().toLowerCase()) {
      'landscape' => LessonVideoDisplayOrientation.landscape,
      'portrait' => LessonVideoDisplayOrientation.portrait,
      _ => throw StateError(
        '$label field "display_orientation" must be landscape or portrait',
      ),
    };
  }

  static LessonVideoDisplayOrientation? fromPlacementPayload(
    Object? payload, {
    required String mediaType,
    required String label,
  }) {
    if (payload is! Map) {
      throw StateError('$label returned a non-object payload');
    }
    final normalizedMediaType = mediaType.trim().toLowerCase();
    final fieldPresent = payload.containsKey('display_orientation');
    final value = fieldPresent ? payload['display_orientation'] : null;
    if (normalizedMediaType != 'video') {
      if (!fieldPresent || value == null) {
        return null;
      }
      throw StateError(
        '$label field "display_orientation" is only valid for video placements',
      );
    }
    if (!fieldPresent || value == null) {
      return LessonVideoDisplayOrientation.landscape;
    }
    return fromWireValue(value, label: label);
  }
}
