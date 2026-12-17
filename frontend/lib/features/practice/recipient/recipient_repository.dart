import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'recipient_models.dart';

class RecipientFailure extends PracticeReadFailure {
  const RecipientFailure({
    super.message,
    super.technical,
    this.code,
    this.entryDenied = false,
  });
  final String? code;
  final bool entryDenied;
  @override
  String toString() => 'RecipientFailure';
}

class RecipientUnknownOutcome implements Exception {
  const RecipientUnknownOutcome();
  @override
  String toString() => 'RecipientUnknownOutcome';
}

class RecipientRead<T> {
  const RecipientRead(this.data, this.text);
  final T data;
  final SurfaceTextBundle text;
}

class RecipientCommand {
  RecipientCommand._(this.kind, this.path, this.body, this.bookingRef);
  final String kind, path;
  final String? bookingRef;
  final Map<String, Object?> body;
  String get id => body['command_id']! as String;
  factory RecipientCommand.fromAction(
    RecipientAction action, {
    String? commandId,
    String? bookingRef,
    bool? held,
    bool? recommends,
    bool notFamily = false,
    String? note,
    String? expectedNoteRevision,
    BookingTermsOffer? acceptedTerms,
  }) {
    if (note != null && note.runes.length > 500) {
      throw const RecipientFailure(code: 'practice_note_too_long');
    }
    final body = <String, Object?>{
      'command_id': commandId ?? const Uuid().v4(),
    };
    final target = action.target;
    final String path;
    if (action.kind == 'book') {
      path = ApiPaths.practiceAccept(target['invitation_token']!);
      body['slot_ref'] = target['slot_ref'];
      if (acceptedTerms != null) {
        body['terms_acceptance'] = Map<String, Object>.unmodifiable({
          'accepted': true,
          'version_id': acceptedTerms.id,
          'sha256': acceptedTerms.hash,
        });
      }
      if (target['rebooks_booking_ref'] case final ref?) {
        body['rebooks_booking_ref'] = ref;
      }
    } else if (action.kind == 'cancel_booking') {
      path = ApiPaths.practiceCancel(target['booking_ref']!);
    } else if ({
      'respond',
      'correct_response',
      'withdraw_response',
      'edit_note',
    }.contains(action.kind)) {
      final isNew = action.kind == 'respond';
      path = isNew
          ? ApiPaths.practiceResponses(target['booking_ref']!)
          : ApiPaths.practiceCorrection(target['response_ref']!);
      if (!isNew) {
        body['expected_response_ref'] = target['response_ref'];
        body['kind'] = switch (action.kind) {
          'correct_response' => 'replace',
          'withdraw_response' => 'withdraw',
          _ => 'note_revision',
        };
      }
      if (action.kind != 'withdraw_response') {
        body['note'] = note;
        if (!isNew) body['expected_note_revision_ref'] = expectedNoteRevision;
      }
      if (isNew || action.kind == 'correct_response') {
        if (held == null || recommends == null) {
          throw const RecipientFailure(technical: true);
        }
        body.addAll({
          'held_as_booked': held,
          'recommends_provider': recommends,
          'not_family_attestation': notFamily,
        });
      }
    } else {
      throw const RecipientFailure(technical: true);
    }
    return RecipientCommand._(
      action.kind,
      path,
      Map.unmodifiable(body),
      bookingRef ?? target['booking_ref'],
    );
  }
  @override
  String toString() => 'RecipientCommand';
}

class RecipientRepository {
  const RecipientRepository(this.client);
  final Dio client;

  Future<Object?> _request(
    String path, {
    RecipientCommand? command,
    Map<String, Object?>? query,
    CancelToken? cancelToken,
  }) async {
    try {
      return (await client.request<Object?>(
        path,
        data: command?.body,
        queryParameters: query,
        cancelToken: cancelToken,
        options: practiceReadOptions().copyWith(
          method: command == null ? 'GET' : 'POST',
        ),
      )).data;
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      RecipientFailure? failure;
      try {
        final envelope = practiceMap(error.response?.data);
        final refusal = SurfaceRefusal.fromResponse(envelope['detail']);
        if (refusal.code.startsWith('practice_') && refusal.facts.isEmpty) {
          failure = RecipientFailure(
            message: refusal.message,
            code: refusal.code,
            entryDenied: status == 401 || status == 403,
          );
        }
      } on Object {
        /* The original response never leaves this boundary. */
      }
      if (command != null &&
          (failure == null ||
              failure.code == 'practice_processing_unavailable')) {
        if (status != 401 && status != 403) {
          throw const RecipientUnknownOutcome();
        }
      }
      throw failure ??
          RecipientFailure(entryDenied: status == 401 || status == 403);
    }
  }

  RecipientRead<T> _read<T>(
    Object? raw,
    T Function(Object?) parse, {
    String bundleId = 'practice.recipient.v1',
  }) {
    try {
      final envelope = practiceMap(raw);
      practiceClosed(envelope, {'data', 'text_bundles'});
      final text = practiceBundle(envelope, bundleId);
      return RecipientRead(parse(envelope['data']), text);
    } on Object {
      throw const RecipientFailure(technical: true);
    }
  }

  Future<SurfaceTextBundle> bootstrap({CancelToken? cancelToken}) async {
    try {
      return await practiceBootstrap(client, cancelToken: cancelToken);
    } on Object {
      throw const RecipientFailure(technical: true);
    }
  }

  Future<RecipientRead<RecipientInvitation>> invitation(
    String token, {
    String? cursor,
    String? rebooksBookingRef,
    CancelToken? cancelToken,
  }) async => _read(
    await _request(
      ApiPaths.practiceInvitation(token),
      query: {
        if (cursor != null) 'cursor': cursor,
        if (rebooksBookingRef != null) 'rebooks_booking_ref': rebooksBookingRef,
      },
      cancelToken: cancelToken,
    ),
    RecipientInvitation.fromResponse,
    bundleId: 'practice.member.v1',
  );

  Future<RecipientRead<RecipientBookingList>> bookings({
    String? cursor,
    CancelToken? cancelToken,
  }) async {
    final raw = await _request(
      ApiPaths.practiceBookings,
      query: {if (cursor != null) 'cursor': cursor},
      cancelToken: cancelToken,
    );
    try {
      final items = practiceList(
        practiceMap(practiceMap(raw)['data'])['items'],
      );
      final recipient = items.any(
        (item) => practiceMap(item)['viewer'] == 'recipient',
      );
      return _read(
        raw,
        RecipientBookingList.fromResponse,
        bundleId: recipient ? 'practice.recipient.v1' : 'practice.member.v1',
      );
    } on Object {
      throw const RecipientFailure(technical: true);
    }
  }

  Future<RecipientRead<RecipientBooking>> booking(
    String ref, {
    CancelToken? cancelToken,
  }) async => _read(
    await _request(ApiPaths.practiceBooking(ref), cancelToken: cancelToken),
    (data) {
      final value = RecipientBooking.fromResponse(data);
      if (value.ref != ref) {
        throw StateError('Recipient target mismatch');
      }
      return value;
    },
  );

  Future<RecipientRead<RecipientResponse>> response(
    String ref, {
    CancelToken? cancelToken,
  }) async => _read(
    await _request(ApiPaths.practiceResponse(ref), cancelToken: cancelToken),
    (data) {
      final value = RecipientResponse.fromResponse(data);
      if (value.bookingRef != ref) {
        throw StateError('Recipient target mismatch');
      }
      return value;
    },
  );

  Future<RecipientRead<RecipientReceipt>> receipt(
    String ref, {
    CancelToken? cancelToken,
  }) async => _read(
    await _request(ApiPaths.practiceReceipt(ref), cancelToken: cancelToken),
    (data) {
      final value = RecipientReceipt.fromResponse(data);
      if (value.ref != ref) {
        throw StateError('Recipient target mismatch');
      }
      return value;
    },
  );

  Future<RecipientRead<RecipientCommandRead>> command(
    String id, {
    CancelToken? cancelToken,
  }) async => _read(
    await _request(ApiPaths.practiceCommand(id), cancelToken: cancelToken),
    (data) {
      final value = RecipientCommandRead.fromResponse(data);
      if (value.id != id) {
        throw StateError('Recipient command mismatch');
      }
      return value;
    },
  );

  Future<RecipientRead<RecipientProjection>> send(
    RecipientCommand command, {
    CancelToken? cancelToken,
  }) async {
    final raw = await _request(
      command.path,
      command: command,
      cancelToken: cancelToken,
    );
    try {
      return _read(raw, (data) {
        if (command.kind == 'book' || command.kind == 'cancel_booking') {
          final booking = RecipientBooking.fromResponse(data);
          final accepted = command.body['terms_acceptance'];
          if (accepted is Map &&
              (booking.termsReceipt?.id != accepted['version_id'] ||
                  booking.termsReceipt?.hash != accepted['sha256'])) {
            throw StateError(
              'Booking result does not confirm the accepted terms',
            );
          }
          return booking;
        }
        if (practiceMap(data)['state'] == 'note_saved') {
          return RecipientNoteReceipt.fromResponse(data);
        }
        return RecipientReceipt.fromResponse(data);
      });
    } on Object {
      throw const RecipientUnknownOutcome();
    }
  }
}
