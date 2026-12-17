import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/recipient/recipient_models.dart';

Map<String, dynamic> recipientFixture(String key) {
  final value = Map<String, dynamic>.from(
    (jsonDecode(File('test/fixtures/dpp_m06/recipient.json').readAsStringSync())
            as Map)[key]
        as Map,
  );
  final data = value['data'];
  if (data is Map && data.containsKey('questions')) {
    data['note_collection_open'] = true;
  }
  return value;
}

Map<String, dynamic> recipientData(String key) =>
    recipientFixture(key)['data'] as Map<String, dynamic>;

void main() {
  test('private note collection fails closed without an explicit boolean', () {
    final data = recipientData('response_empty');
    data['note_collection_open'] = false;
    final closed = RecipientResponse.fromResponse(data);
    expect(closed.noteCollectionOpen, isFalse);
    expect(closed.actions.single.kind, 'respond');
    data.remove('note_collection_open');
    expect(RecipientResponse.fromResponse(data).noteCollectionOpen, isFalse);
    data['note_collection_open'] = 'true';
    expect(() => RecipientResponse.fromResponse(data), throwsStateError);
  });

  test(
    'Exported invitation fixtures contain no usable credentials',
    () {
      final fixture =
          jsonDecode(
                File('test/fixtures/dpp_m06/recipient.json').readAsStringSync(),
              )
              as Map;
      final invitation = RecipientInvitation.fromResponse(
        recipientData('invitation'),
      );
      final target =
          invitation.slots.single.actions.single.target['invitation_token'];
      expect(fixture['invitation_token'] == 'fixture-only', isTrue);
      expect(target == 'fixture-only', isTrue);
      expect(fixture['invitation_token'] == target, isTrue);
      expect(
        RegExp(r'^[0-9a-f]{32}\.[A-Za-z0-9_-]{43}$').hasMatch(target!),
        isFalse,
      );
    },
  );

  test(
    'real invitation, own bookings and phone projections parse without private provider progress',
    () {
      final invitation = RecipientInvitation.fromResponse(
        recipientData('invitation'),
      );
      expect(invitation.slots.single.actions.single.kind, 'book');
      final booking = RecipientBooking.fromResponse(recipientData('booking'));
      expect(booking.phone!.number, '+46701740605');
      expect(booking.actions.map((a) => a.kind), contains('cancel_booking'));
      expect(
        RecipientBookingList.fromResponse(recipientData('booking_list')).items,
        hasLength(1),
      );
      expect(
        RecipientBooking.fromResponse(recipientData('cancelled_booking')).phone,
        isNull,
      );
      expect(
        RecipientBooking.fromResponse(
          recipientData('contact_hidden_booking'),
        ).phone,
        isNull,
      );
    },
  );

  test(
    'real empty, corrected, note-only and withdrawn response shapes stay distinct',
    () {
      final empty = RecipientResponse.fromResponse(
        recipientData('response_empty'),
      );
      expect(empty.latest, isNull);
      expect(empty.actions.single.kind, 'respond');
      final submitted = RecipientResponse.fromResponse(
        recipientData('response_submitted'),
      );
      expect(submitted.latest!.note, 'Syntetisk egen anteckning.');
      expect(
        submitted.actions.map((a) => a.kind),
        containsAll([
          'edit_note',
          'correct_response',
          'withdraw_response',
          'view_receipt',
        ]),
      );
      final noted = RecipientResponse.fromResponse(
        recipientData('response_note_updated'),
      );
      expect(noted.latest!.note!.runes.length, 500);
      final corrected = RecipientResponse.fromResponse(
        recipientData('response_corrected'),
      );
      expect(corrected.latest!.held, isFalse);
      expect(corrected.latest!.notFamily, isFalse);
      final withdrawn = RecipientResponse.fromResponse(
        recipientData('response_withdrawn'),
      );
      expect(withdrawn.latest!.withdrawn, isTrue);
      expect(withdrawn.latest!.note, isNull);
      expect(
        RecipientResponse.fromResponse(
          recipientData('response_window_closed'),
        ).actions.map((a) => a.kind),
        isNot(contains('respond')),
      );
    },
  );

  test(
    'R-only pending receipt is never counted; real Q receipt and training receipt differ',
    () {
      final pending = RecipientReceipt.fromResponse(
        recipientData('pending_receipt'),
      );
      expect(pending.state, 'received_not_counted');
      expect(pending.processingPresentation, isNotNull);
      expect(
        RecipientReceipt.fromResponse(recipientData('counted_receipt')).state,
        'counted',
      );
      expect(
        RecipientReceipt.fromResponse(recipientData('training_receipt')).state,
        'not_counted',
      );
      expect(
        RecipientReceipt.fromResponse(
          recipientData('correction_receipt'),
        ).state,
        'correction_recorded',
      );
      expect(
        RecipientReceipt.fromResponse(
          recipientData('withdrawal_receipt'),
        ).state,
        'correction_recorded',
      );
      expect(
        RecipientNoteReceipt.fromResponse(
          recipientData('note_receipt'),
        ).revisionRef,
        isNotEmpty,
      );
    },
  );

  test(
    'real command reads distinguish booking reference, confirmation and note receipt',
    () {
      expect(
        RecipientCommandRead.fromResponse(
          recipientData('accept_command'),
        ).resourceRef,
        isNotNull,
      );
      expect(
        RecipientCommandRead.fromResponse(
          recipientData('cancel_command'),
        ).resourceRef,
        isNotNull,
      );
      expect(
        RecipientCommandRead.fromResponse(
          recipientData('response_command'),
        ).receipt,
        isA<RecipientReceipt>(),
      );
      expect(
        RecipientCommandRead.fromResponse(
          recipientData('note_command'),
        ).receipt,
        isA<RecipientNoteReceipt>(),
      );
    },
  );

  test(
    'closed receipt excludes grade, recovery reference, credential and learner counts',
    () {
      for (final key in [
        'credential',
        'credential_id',
        'qualified_count',
        'attempt',
        'recovery_ref',
        'student_display_name',
        'report',
      ]) {
        final value = recipientData('pending_receipt')..[key] = 'private';
        expect(
          () => RecipientReceipt.fromResponse(value),
          throwsStateError,
          reason: key,
        );
      }
      final bad = recipientData('pending_receipt')..['processing'] = 'success';
      expect(() => RecipientReceipt.fromResponse(bad), throwsStateError);
    },
  );

  test(
    'closed nested fields and action targets reject alternate authorities',
    () {
      final booking = recipientData('booking');
      (booking['phone'] as Map)['owner_id'] = 'other';
      expect(() => RecipientBooking.fromResponse(booking), throwsStateError);
      final response = recipientData('response_empty');
      (response['family_attestation'] as Map)['default_checked'] = true;
      expect(() => RecipientResponse.fromResponse(response), throwsStateError);
      final invitation = recipientData('invitation');
      (invitation['slots'][0]['actions'][0]['target'] as Map)['credential_id'] =
          'private';
      expect(
        () => RecipientInvitation.fromResponse(invitation),
        throwsStateError,
      );
      final unknown = recipientData('booking')..['viewer'] = 'provider';
      expect(() => RecipientBooking.fromResponse(unknown), throwsStateError);
      final presentation = recipientData('booking');
      (presentation['presentation'] as Map)['body'] = '{unresolved}';
      expect(
        () => RecipientBooking.fromResponse(presentation),
        throwsStateError,
      );
    },
  );

  test(
    'diagnostic representations never serialize token, phone, private note or refs',
    () {
      final invitation = RecipientInvitation.fromResponse(
        recipientData('invitation'),
      );
      final booking = RecipientBooking.fromResponse(recipientData('booking'));
      final response = RecipientResponse.fromResponse(
        recipientData('response_submitted'),
      );
      expect(
        invitation.slots.single.actions.single.toString(),
        'RecipientAction',
      );
      expect(booking.phone.toString(), 'RecipientPhone');
      expect(response.latest.toString(), 'RecipientAnswer');
      expect(response.toString(), 'RecipientProjection');
    },
  );
}
