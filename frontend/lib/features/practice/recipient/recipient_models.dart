import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';

Map<String, Object?> _closed(
  Object? raw,
  Set<String> keys, {
  Set<String> optional = const {},
}) {
  final value = practiceMap(raw);
  practiceClosed(value, keys);
  if (keys.difference(optional).any((key) => !value.containsKey(key))) {
    throw StateError('Incomplete recipient projection');
  }
  return value;
}

SurfacePresentation _presentation(Object? raw, {String required = 'body'}) {
  final value = _closed(
    raw,
    {'title', 'body', 'status', 'label', 'help'},
    optional: {
      'title',
      'body',
      'status',
      'label',
      'help',
    }.difference({required}),
  );
  return practicePresentation(value, requiredFields: {required});
}

DateTime _instant(Object? raw) {
  final value = DateTime.tryParse(practiceString(raw));
  if (value == null) throw StateError('Invalid recipient time');
  return value.toUtc();
}

String _enum(Object? raw, Set<String> values) {
  final value = practiceString(raw);
  if (!values.contains(value)) throw StateError('Unknown recipient state');
  return value;
}

String _identity(Object? name, Object? fallback) {
  final text = fallback == null ? null : _presentation(fallback).text('body');
  return name == null ? practiceString(text) : practiceString(name);
}

String? _more(Object? raw) => raw == null
    ? null
    : practiceString(_closed(raw, {'more_label'})['more_label']);

class RecipientAction {
  RecipientAction._(this.kind, this.target, this.label);
  final String kind, label;
  final Map<String, String> target;
  static const targets = <String, Set<String>>{
    'book': {'invitation_token', 'slot_ref', 'rebooks_booking_ref'},
    'view_booking': {'booking_ref'},
    'cancel_booking': {'booking_ref'},
    'respond': {'booking_ref'},
    'view_response': {'booking_ref'},
    'correct_response': {'response_ref'},
    'withdraw_response': {'response_ref'},
    'edit_note': {'response_ref'},
    'view_receipt': {'receipt_ref'},
    'read_command': {'command_id'},
    'open_rebooking': {'invitation_url', 'rebooks_booking_ref'},
  };
  factory RecipientAction.fromResponse(Object? raw) {
    final value = _closed(raw, {'kind', 'target', 'presentation'});
    final kind = _enum(value['kind'], targets.keys.toSet());
    final target = _closed(
      value['target'],
      targets[kind]!,
      optional: kind == 'book' ? {'rebooks_booking_ref'} : const {},
    );
    return RecipientAction._(
      kind,
      Map.unmodifiable(
        target.map((key, value) => MapEntry(key, practiceString(value))),
      ),
      _presentation(value['presentation'], required: 'label').text('label'),
    );
  }
  @override
  String toString() => 'RecipientAction';
}

List<RecipientAction> _actions(Object? raw, Set<String> allowed) {
  final actions = practiceList(raw).map(RecipientAction.fromResponse).toList();
  if (actions.any((action) => !allowed.contains(action.kind))) {
    throw StateError('Action outside recipient surface');
  }
  return List.unmodifiable(actions);
}

abstract class RecipientProjection {
  SurfacePresentation get presentation;
  List<RecipientAction> get actions;
  @override
  String toString() => 'RecipientProjection';
}

class RecipientSlot extends RecipientProjection {
  RecipientSlot._(this.ref, this.schedule, this.presentation, this.actions);
  final String ref, schedule;
  @override
  final SurfacePresentation presentation;
  @override
  final List<RecipientAction> actions;
  factory RecipientSlot.fromResponse(Object? raw) {
    final value = _closed(raw, {
      'slot_ref',
      'starts_at',
      'ends_at',
      'duration_minutes',
      'schedule_display',
      'presentation',
      'actions',
    });
    _instant(value['starts_at']);
    _instant(value['ends_at']);
    if (value['duration_minutes'] is! int) throw StateError('Invalid duration');
    return RecipientSlot._(
      practiceString(value['slot_ref']),
      practiceString(value['schedule_display']),
      _presentation(value['presentation']),
      _actions(value['actions'], {'book'}),
    );
  }
}

const _documentFields = {
  'version_id',
  'version',
  'version_date',
  'sha256',
  'text',
};
const _offerLabels = {
  'select_slot',
  'offer',
  'counterparty',
  'read',
  'accept',
  'required',
  'book',
  'back',
  'save',
  'save_error',
};
const _receiptLabels = {'accepted', 'read', 'save', 'save_error'};

Map<String, String> _labels(Object? value, Set<String> fields) =>
    Map.unmodifiable(
      _closed(
        value,
        fields,
      ).map((key, text) => MapEntry(key, practiceString(text))),
    );

class BookingTermsDocument {
  BookingTermsDocument._(Map<String, Object?> value)
    : id = practiceString(value['version_id']),
      version = practiceString(value['version']),
      date = practiceString(value['version_date']),
      hash = practiceString(value['sha256']),
      text = practiceString(value['text']) {
    if (sha256.convert(utf8.encode(text)).toString() != hash) {
      throw StateError('Mismatched booking terms content');
    }
  }
  final String id, version, date, hash, text;
}

class BookingTermsOffer extends BookingTermsDocument {
  BookingTermsOffer._(super.value)
    : labels = _labels(value['presentation'], _offerLabels),
      super._();
  final Map<String, String> labels;
  factory BookingTermsOffer.fromResponse(Object? raw) =>
      BookingTermsOffer._(_closed(raw, {..._documentFields, 'presentation'}));
}

class BookingTermsReceipt extends BookingTermsDocument {
  BookingTermsReceipt._(Map<String, Object?> value, String bookingRef)
    : copy = practiceString(value['copy_text']),
      labels = _labels(value['presentation'], _receiptLabels),
      super._(value) {
    if (value['booking_ref'] != bookingRef || !copy.endsWith(text)) {
      throw StateError('Mismatched booking terms receipt');
    }
    _instant(value['accepted_at']);
    _instant(value['starts_at']);
    _instant(value['ends_at']);
  }
  final String copy;
  final Map<String, String> labels;
  factory BookingTermsReceipt.fromResponse(Object? raw, String bookingRef) =>
      BookingTermsReceipt._(
        _closed(raw, {
          ..._documentFields,
          'booking_ref',
          'starts_at',
          'ends_at',
          'accepted_at',
          'copy_text',
          'presentation',
        }),
        bookingRef,
      );
}

class RecipientInvitation extends RecipientProjection {
  RecipientInvitation._(
    this.ref,
    this.provider,
    this.family,
    this.slots,
    this.terms,
    this.cursor,
    this.moreLabel,
    this.presentation,
  );
  final String ref, provider, family;
  final String? cursor, moreLabel;
  final List<RecipientSlot> slots;
  final BookingTermsOffer? terms;
  @override
  final SurfacePresentation presentation;
  @override
  List<RecipientAction> get actions => const [];
  factory RecipientInvitation.fromResponse(Object? raw) {
    final value = _closed(
      raw,
      {
        'link_ref',
        'provider_display_name',
        'provider_name_presentation',
        'course_family_label',
        'slots',
        'booking_terms',
        'next_cursor',
        'list_presentation',
        'presentation',
        'actions',
      },
      optional: {'booking_terms'},
    );
    _actions(value['actions'], {});
    return RecipientInvitation._(
      practiceString(value['link_ref']),
      _identity(
        value['provider_display_name'],
        value['provider_name_presentation'],
      ),
      practiceString(value['course_family_label']),
      List.unmodifiable(
        practiceList(value['slots']).map(RecipientSlot.fromResponse),
      ),
      value['booking_terms'] == null
          ? null
          : BookingTermsOffer.fromResponse(value['booking_terms']),
      practiceNullableString(value['next_cursor']),
      _more(value['list_presentation']),
      _presentation(value['presentation']),
    );
  }
}

class RecipientPhone {
  RecipientPhone._(this.number, this.label, this.visibleUntil);
  final String number, label;
  final DateTime visibleUntil;
  factory RecipientPhone.fromResponse(Object? raw) {
    final value = _closed(raw, {'number', 'label', 'visible_until'});
    return RecipientPhone._(
      practiceString(value['number']),
      practiceString(value['label']),
      _instant(value['visible_until']),
    );
  }
  @override
  String toString() => 'RecipientPhone';
}

const _bookingBase = {
  'booking_ref',
  'qualification_round_ref',
  'starts_at',
  'ends_at',
  'schedule_display',
  'state',
  'rebooks_booking_ref',
  'presentation',
  'actions',
  'viewer',
};

class RecipientBooking extends RecipientProjection {
  RecipientBooking._(
    this.ref,
    this.roundRef,
    this.state,
    this.provider,
    this.schedule,
    this.phone,
    this.phonePresentation,
    this.receiptRef,
    this.termsReceipt,
    this.presentation,
    this.actions,
  );
  final String ref, roundRef, state, provider, schedule;
  final String? receiptRef;
  final BookingTermsReceipt? termsReceipt;
  final RecipientPhone? phone;
  final SurfacePresentation phonePresentation;
  @override
  final SurfacePresentation presentation;
  @override
  final List<RecipientAction> actions;
  factory RecipientBooking.fromResponse(Object? raw) {
    final value = _closed(
      raw,
      {
        ..._bookingBase,
        'provider_display_name',
        'provider_name_presentation',
        'phone',
        'phone_presentation',
        'response_receipt',
        'terms_receipt',
      },
      optional: {'terms_receipt'},
    );
    if (value['viewer'] != 'recipient') {
      throw StateError('Wrong booking viewer');
    }
    _instant(value['starts_at']);
    _instant(value['ends_at']);
    practiceNullableString(value['rebooks_booking_ref']);
    final receipt = value['response_receipt'];
    return RecipientBooking._(
      practiceString(value['booking_ref']),
      practiceString(value['qualification_round_ref']),
      _enum(value['state'], {
        'booked',
        'cancelled',
        'awaiting_response',
        'response_closed',
        'response_received',
      }),
      _identity(
        value['provider_display_name'],
        value['provider_name_presentation'],
      ),
      practiceString(value['schedule_display']),
      value['phone'] == null
          ? null
          : RecipientPhone.fromResponse(value['phone']),
      _presentation(value['phone_presentation']),
      receipt == null
          ? null
          : practiceString(_closed(receipt, {'receipt_ref'})['receipt_ref']),
      value['terms_receipt'] == null
          ? null
          : BookingTermsReceipt.fromResponse(
              value['terms_receipt'],
              practiceString(value['booking_ref']),
            ),
      _presentation(value['presentation']),
      _actions(value['actions'], {
        'view_booking',
        'cancel_booking',
        'view_response',
        'view_receipt',
        'open_rebooking',
      }),
    );
  }
}

class RecipientBookingList extends RecipientProjection {
  RecipientBookingList._(
    this.items,
    this.cursor,
    this.moreLabel,
    this.presentation,
  );
  final List<RecipientBooking> items;
  final String? cursor, moreLabel;
  @override
  final SurfacePresentation presentation;
  @override
  List<RecipientAction> get actions => const [];
  factory RecipientBookingList.fromResponse(Object? raw) {
    final value = _closed(raw, {
      'items',
      'next_cursor',
      'list_presentation',
      'presentation',
    });
    final items = <RecipientBooking>[];
    for (final rawItem in practiceList(value['items'])) {
      final item = practiceMap(rawItem);
      if (item['viewer'] == 'provider') {
        _closed(item, {
          ..._bookingBase,
          'recipient_display_name',
          'recipient_name_presentation',
        });
      } else {
        items.add(RecipientBooking.fromResponse(item));
      }
    }
    return RecipientBookingList._(
      List.unmodifiable(items),
      practiceNullableString(value['next_cursor']),
      _more(value['list_presentation']),
      _presentation(value['presentation']),
    );
  }
}

class RecipientReceipt extends RecipientProjection {
  RecipientReceipt._(
    this.state,
    this.ref,
    this.roundRef,
    this.receivedAt,
    this.presentation,
    this.processingPresentation,
  );
  final String state, ref, roundRef;
  final DateTime receivedAt;
  @override
  final SurfacePresentation presentation;
  final SurfacePresentation? processingPresentation;
  @override
  List<RecipientAction> get actions => const [];
  factory RecipientReceipt.fromResponse(Object? raw) {
    final value = practiceMap(raw);
    final state = _enum(value['state'], {
      'received_not_counted',
      'counted',
      'not_counted',
      'correction_recorded',
    });
    final keys = {
      'state',
      'receipt_ref',
      'received_at',
      'qualification_round_ref',
      'presentation',
    };
    SurfacePresentation? processingText;
    if (state == 'received_not_counted') {
      keys.add('processing');
      final processing = _enum(value['processing'], {
        'retry_pending',
        'recovery_required',
        'recovery_recorded',
      });
      if (processing == 'retry_pending') {
        keys.add('processing_presentation');
        processingText = _presentation(value['processing_presentation']);
      } else {
        keys.add('recovery');
        final recovery = _closed(value['recovery'], {'state', 'presentation'});
        if (recovery['state'] != processing.substring('recovery_'.length)) {
          throw StateError('Mismatched recipient recovery');
        }
        processingText = _presentation(recovery['presentation']);
      }
    }
    _closed(value, keys);
    return RecipientReceipt._(
      state,
      practiceString(value['receipt_ref']),
      practiceString(value['qualification_round_ref']),
      _instant(value['received_at']),
      _presentation(value['presentation']),
      processingText,
    );
  }
}

class RecipientNoteReceipt extends RecipientProjection {
  RecipientNoteReceipt._(this.responseRef, this.revisionRef, this.presentation);
  final String responseRef, revisionRef;
  @override
  final SurfacePresentation presentation;
  @override
  List<RecipientAction> get actions => const [];
  factory RecipientNoteReceipt.fromResponse(Object? raw) {
    final value = _closed(raw, {
      'state',
      'response_ref',
      'note_revision_ref',
      'received_at',
      'presentation',
    });
    if (value['state'] != 'note_saved') {
      throw StateError('Invalid note receipt');
    }
    _instant(value['received_at']);
    return RecipientNoteReceipt._(
      practiceString(value['response_ref']),
      practiceString(value['note_revision_ref']),
      _presentation(value['presentation']),
    );
  }
}

class RecipientAnswer {
  RecipientAnswer._(
    this.ref,
    this.withdrawn,
    this.held,
    this.recommends,
    this.notFamily,
    this.note,
    this.noteRevision,
  );
  final String ref;
  final bool withdrawn;
  final bool? held, recommends, notFamily;
  final String? note, noteRevision;
  factory RecipientAnswer.fromResponse(Object? raw) {
    final value = practiceMap(raw);
    final withdrawn = practiceBool(value['withdrawn']);
    _closed(value, {
      'withdrawn',
      'response_ref',
      'note',
      'note_revision_ref',
      if (withdrawn)
        'withdrawn_response_ref'
      else ...{
        'held_as_booked',
        'recommends_provider',
        'not_family_attestation',
      },
    });
    if (withdrawn) {
      practiceString(value['withdrawn_response_ref']);
      if (value['note'] != null || value['note_revision_ref'] != null) {
        throw StateError('Withdrawn note disclosed');
      }
    }
    final note = practiceNullableString(value['note']);
    if (note != null && note.runes.length > 500) {
      throw StateError('Invalid private note');
    }
    return RecipientAnswer._(
      practiceString(value['response_ref']),
      withdrawn,
      withdrawn ? null : practiceBool(value['held_as_booked']),
      withdrawn ? null : practiceBool(value['recommends_provider']),
      withdrawn ? null : practiceBool(value['not_family_attestation']),
      note,
      practiceNullableString(value['note_revision_ref']),
    );
  }
  @override
  String toString() => 'RecipientAnswer';
}

class RecipientResponse extends RecipientProjection {
  RecipientResponse._(
    this.bookingRef,
    this.roundRef,
    this.noteCollectionOpen,
    this.questions,
    this.attestation,
    this.latest,
    this.receipt,
    this.rule,
    this.presentation,
    this.actions,
  );
  final String bookingRef, roundRef;
  final bool noteCollectionOpen;
  final Map<String, String> questions, attestation;
  final RecipientAnswer? latest;
  final RecipientReceipt? receipt;
  final SurfacePresentation rule;
  @override
  final SurfacePresentation presentation;
  @override
  final List<RecipientAction> actions;
  factory RecipientResponse.fromResponse(Object? raw) {
    final value = _closed(
      raw,
      {
        'booking_ref',
        'qualification_round_ref',
        'qualification_rule_presentation',
        'note_collection_open',
        'questions',
        'family_attestation',
        'latest_response',
        'latest_receipt',
        'presentation',
        'actions',
      },
      optional: {'note_collection_open'},
    );
    if (value.containsKey('note_collection_open') &&
        value['note_collection_open'] is! bool) {
      throw StateError('Invalid private note collection state');
    }
    final questions = _closed(value['questions'], {
      'held_as_booked',
      'recommends_provider',
      'note_label',
      'note_help',
      'answer_options',
    });
    final options = _closed(questions['answer_options'], {'yes', 'no'});
    final attestation = _closed(value['family_attestation'], {
      'control',
      'default_checked',
      'label',
      'help',
      'limitation',
    });
    if (attestation['control'] != 'checkbox' ||
        attestation['default_checked'] != false) {
      throw StateError('Invalid family attestation control');
    }
    return RecipientResponse._(
      practiceString(value['booking_ref']),
      practiceString(value['qualification_round_ref']),
      value['note_collection_open'] == true,
      Map.unmodifiable({
        for (final key in [
          'held_as_booked',
          'recommends_provider',
          'note_label',
          'note_help',
        ])
          key: practiceString(questions[key]),
        'yes': practiceString(options['yes']),
        'no': practiceString(options['no']),
      }),
      Map.unmodifiable({
        for (final key in ['label', 'help', 'limitation'])
          key: practiceString(attestation[key]),
      }),
      value['latest_response'] == null
          ? null
          : RecipientAnswer.fromResponse(value['latest_response']),
      value['latest_receipt'] == null
          ? null
          : RecipientReceipt.fromResponse(value['latest_receipt']),
      _presentation(value['qualification_rule_presentation']),
      _presentation(value['presentation']),
      _actions(value['actions'], {
        'respond',
        'correct_response',
        'withdraw_response',
        'edit_note',
        'view_receipt',
      }),
    );
  }
}

class RecipientCommandRead {
  RecipientCommandRead._(this.id, this.resourceRef, this.receipt);
  final String id;
  final String? resourceRef;
  final RecipientProjection? receipt;
  factory RecipientCommandRead.fromResponse(Object? raw) {
    final value = _closed(raw, {
      'command_id',
      'state',
      'result',
      'presentation',
      'actions',
    });
    if (value['state'] != 'recorded') throw StateError('Unrecorded command');
    _presentation(value['presentation']);
    _actions(value['actions'], {'read_command', 'view_receipt'});
    final result = practiceMap(value['result']);
    final kind = _enum(result['kind'], {
      'resource',
      'response_receipt',
      'note_revision',
    });
    String? resource;
    RecipientProjection? receipt;
    if (kind == 'resource') {
      _closed(result, {'kind', 'resource_kind', 'resource_ref'});
      if (result['resource_kind'] != 'booking') {
        throw StateError('Wrong recipient resource');
      }
      resource = practiceString(result['resource_ref']);
    } else {
      _closed(result, {'kind', 'receipt'});
      receipt = kind == 'note_revision'
          ? RecipientNoteReceipt.fromResponse(result['receipt'])
          : RecipientReceipt.fromResponse(result['receipt']);
    }
    return RecipientCommandRead._(
      practiceString(value['command_id']),
      resource,
      receipt,
    );
  }
  @override
  String toString() => 'RecipientCommandRead';
}
