import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';

enum QualityText {
  title('practice.quality.title'),
  body('practice.quality.body'),
  warning('practice.quality.warning'),
  ownTeacher('practice.relationship.own_teacher'),
  mutual('practice.relationship.mutual'),
  more('practice.action.more'),
  loading('practice.bootstrap.operator.loading'),
  retry('practice.bootstrap.operator.retry'),
  failed('practice.bootstrap.operator.load_failed'),
  technical('practice.bootstrap.operator.technical_failed');

  const QualityText(this.id);
  final String id;
}

Map<String, Object?> _closed(Object? value, Set<String> fields) {
  final map = practiceMap(value);
  if (map.length != fields.length || !map.keys.every(fields.contains)) {
    throw const FormatException('Invalid quality projection');
  }
  return map;
}

List<String> _refs(Object? value) =>
    practiceList(value).map(practiceString).toList(growable: false);

DateTime _instant(Object? value) {
  final text = practiceString(value);
  if (!RegExp(r'(?:[zZ]|[+-]\d{2}:\d{2})$').hasMatch(text)) {
    throw const FormatException('Invalid quality instant');
  }
  return DateTime.parse(text);
}

String _bound(Object? value, SurfaceTextBundle texts, QualityText key) {
  final text = practiceString(value);
  if (text != texts.text(key.id)) {
    throw const FormatException('Invalid quality text');
  }
  return text;
}

typedef _Envelope = ({Object? data, SurfaceTextBundle texts});

_Envelope _envelope(Object? value) {
  final raw = _closed(value, {'data', 'text_bundles'});
  final bundles = practiceList(raw['text_bundles']);
  if (bundles.length != 1 ||
      practiceMap(bundles.single)['bundle_id'] != 'practice.operator.v1') {
    throw const FormatException('Invalid quality bundle');
  }
  return (
    data: raw['data'],
    texts: practiceBundle(raw, 'practice.operator.v1'),
  );
}

class QualityEntry {
  QualityEntry._(Map<String, Object?> row, SurfaceTextBundle texts)
    : ref = practiceString(row['quality_ref']),
      credential = practiceString(row['credential_ref']),
      bookings = _refs(row['booking_refs']),
      actors = _refs(row['actor_refs']),
      corrections = _refs(row['correction_refs']) {
    if (practiceList(row['actions']).isNotEmpty) {
      throw const FormatException('Invalid quality action');
    }
    schedules = practiceList(row['session_times'])
        .map((raw) {
          final time = _closed(raw, {
            'starts_at',
            'ends_at',
            'schedule_display',
          });
          if (!_instant(time['ends_at']).isAfter(_instant(time['starts_at']))) {
            throw const FormatException('Invalid quality session');
          }
          return practiceString(time['schedule_display']);
        })
        .toList(growable: false);
    final flags = [
      if (practiceBool(row['own_teacher_recipient'])) QualityText.ownTeacher,
      if (practiceBool(row['mutual_confirmation'])) QualityText.mutual,
    ];
    final relations = practiceList(row['relationship_presentations']);
    relationships = relations
        .map((raw) => practiceString(_closed(raw, {'body'})['body']))
        .toList(growable: false);
    if (flags.length != relationships.length ||
        !flags.every((flag) => relationships.contains(texts.text(flag.id)))) {
      throw const FormatException('Invalid quality indicators');
    }
    warning = switch (row['warning_state']) {
      'none' => false,
      'correction_after_issue' => true,
      _ => throw const FormatException('Unknown quality state'),
    };
    final presentation = _closed(row['presentation'], {'title', 'body'});
    title = _bound(presentation['title'], texts, QualityText.title);
    body = _bound(
      presentation['body'],
      texts,
      warning ? QualityText.warning : QualityText.body,
    );
  }

  static QualityEntry _from(Object? value, SurfaceTextBundle texts) =>
      QualityEntry._(
        _closed(value, {
          'quality_ref',
          'credential_ref',
          'booking_refs',
          'actor_refs',
          'session_times',
          'own_teacher_recipient',
          'mutual_confirmation',
          'relationship_presentations',
          'correction_refs',
          'warning_state',
          'presentation',
          'actions',
        }),
        texts,
      );

  factory QualityEntry.fromResponse(
    Object? value, {
    required String expectedRef,
  }) {
    final envelope = _envelope(value);
    final entry = _from(envelope.data, envelope.texts);
    if (entry.ref != expectedRef) {
      throw const FormatException('Quality context changed');
    }
    return entry;
  }

  final String ref, credential;
  final List<String> bookings, actors, corrections;
  late final List<String> schedules, relationships;
  late final String title, body;
  late final bool warning;
}

class QualityPageResult {
  QualityPageResult.fromResponse(Object? value) {
    final envelope = _envelope(value);
    final row = _closed(envelope.data, {
      'items',
      'next_cursor',
      'list_presentation',
      'presentation',
    });
    items = practiceList(row['items'])
        .map((item) => QualityEntry._from(item, envelope.texts))
        .toList(growable: false);
    if (items.map((entry) => entry.ref).toSet().length != items.length) {
      throw const FormatException('Duplicate quality entry');
    }
    next = row['next_cursor'] == null
        ? null
        : practiceString(row['next_cursor']);
    if ((next == null) != (row['list_presentation'] == null)) {
      throw const FormatException('Invalid quality pagination');
    }
    more = next == null
        ? null
        : _bound(
            _closed(row['list_presentation'], {'more_label'})['more_label'],
            envelope.texts,
            QualityText.more,
          );
    final presentation = _closed(row['presentation'], {'title', 'body'});
    title = _bound(presentation['title'], envelope.texts, QualityText.title);
    body = _bound(presentation['body'], envelope.texts, QualityText.body);
  }

  late final List<QualityEntry> items;
  late final String title, body;
  late final String? next, more;
}
