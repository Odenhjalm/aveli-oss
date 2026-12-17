import 'package:flutter/foundation.dart';

@immutable
class SurfacePresentation {
  const SurfacePresentation._(this._fields);

  static const SurfacePresentation empty = SurfacePresentation._({});

  final Map<String, String> _fields;

  factory SurfacePresentation.fromResponse(
    Object? payload, {
    Set<String> requiredFields = const <String>{},
  }) {
    if (payload is! Map) {
      throw StateError('Missing completed presentation');
    }
    final fields = <String, String>{};
    for (final entry in payload.entries) {
      final key = entry.key;
      final value = entry.value;
      if (key is! String ||
          key.isEmpty ||
          value is! String ||
          value.trim().isEmpty) {
        throw StateError('Invalid completed presentation field');
      }
      if (RegExp(r'\{[^{}]+\}').hasMatch(value)) {
        throw StateError('Unresolved presentation field: $key');
      }
      fields[key] = value;
    }
    if (!fields.keys.toSet().containsAll(requiredFields)) {
      throw StateError('Missing required completed presentation fields');
    }
    return SurfacePresentation._(Map<String, String>.unmodifiable(fields));
  }

  String text(String field) {
    final value = _fields[field];
    if (value == null) {
      throw StateError('Missing completed presentation field: $field');
    }
    return value;
  }

  String? optional(String field) => _fields[field];
}

@immutable
class SurfaceRefusal {
  const SurfaceRefusal({
    required this.code,
    required this.facts,
    required this.message,
  });

  final String code;
  final Map<String, Object?> facts;
  final String message;

  factory SurfaceRefusal.fromResponse(Object? payload) {
    if (payload is! Map) {
      throw StateError('Invalid backend refusal');
    }
    final code = payload['code'];
    final facts = payload['facts'];
    final message = payload['message'];
    if (code is! String ||
        code.isEmpty ||
        facts is! Map ||
        message is! String ||
        message.trim().isEmpty ||
        RegExp(r'\{[^{}]+\}').hasMatch(message)) {
      throw StateError('Missing completed refusal message or facts');
    }
    return SurfaceRefusal(
      code: code,
      facts: Map<String, Object?>.unmodifiable(
        Map<String, Object?>.from(facts),
      ),
      message: message,
    );
  }
}
