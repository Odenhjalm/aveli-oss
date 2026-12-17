import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'student_models.dart';

class StudentFailure implements Exception {
  const StudentFailure({
    this.message,
    this.uncertain = false,
    this.denied = false,
    this.technical = false,
    this.commandMissing = false,
  });
  final String? message;
  final bool uncertain, denied, technical, commandMissing;
  @override
  String toString() => 'StudentFailure';
}

class StudentCommand {
  StudentCommand({
    required this.path,
    required this.method,
    required this.id,
    required Map<String, Object?> body,
  }) : body = Map.unmodifiable(body);
  final String path, method, id;
  final Map<String, Object?> body;
  @override
  String toString() => 'StudentCommand';
}

class StudentCommandReceipt {
  StudentCommandReceipt(Object? raw, String id) {
    final d = studentData(raw),
        result = practiceMap(studentData(raw)['result']);
    if (d['command_id'] != id ||
        d['state'] != 'recorded' ||
        result['kind'] != 'resource' ||
        !{
          'contact',
          'link',
          'slot',
          'booking',
          'reflection',
        }.contains(result['resource_kind'])) {
      throw StateError('Invalid command receipt');
    }
    resourceKind = practiceString(result['resource_kind']);
    resourceRef = result['resource_ref'] == null
        ? null
        : studentId(result['resource_ref']);
    message = practicePresentation(d['presentation']).text('body');
  }
  late final String resourceKind, message;
  late final String? resourceRef;
}

final studentPracticeRepositoryProvider = Provider<StudentRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
  return StudentRepository(ref.watch(apiClientProvider).raw);
});

class StudentRepository {
  StudentRepository(this.client, {String Function()? newCommandId})
    : newCommandId = newCommandId ?? const Uuid().v4;
  final Dio client;
  final String Function() newCommandId;
  String _base(String family, String round) =>
      '/practice/families/${Uri.encodeComponent(studentId(family))}/rounds/${Uri.encodeComponent(studentId(round))}';

  Future<Object?> request(
    String path, {
    String method = 'GET',
    Map<String, Object?>? query,
    Map<String, Object?>? body,
    CancelToken? cancelToken,
  }) async {
    try {
      return (await client.request<Object?>(
        path,
        data: body,
        queryParameters: query,
        options: practiceReadOptions().copyWith(method: method),
        cancelToken: cancelToken,
      )).data;
    } on DioException catch (error) {
      final code = error.response?.statusCode;
      String? message;
      var commandMissing = false;
      final raw = error.response?.data;
      if (raw is Map && raw['detail'] is Map) {
        try {
          final refusal = SurfaceRefusal.fromResponse(raw['detail']);
          commandMissing = refusal.code == 'practice_command_not_found';
          if ((refusal.code.startsWith('practice_') ||
                  refusal.code.startsWith('material_') ||
                  refusal.code == 'qualification_evidence_unavailable') &&
              refusal.facts.isEmpty) {
            message = refusal.message;
          }
        } on StateError {
          /* Closed generic recovery below. */
        }
      }
      throw StudentFailure(
        message: message,
        commandMissing: commandMissing,
        denied: code == 401 || code == 403 || code == 404 || code == 410,
        uncertain: method != 'GET' && (code == null || code >= 500),
      );
    }
  }

  Future<T> _parsed<T>(Future<Object?> call, T Function(Object?) parse) async {
    try {
      return parse(await call);
    } on StudentFailure {
      rethrow;
    } catch (_) {
      throw const StudentFailure(technical: true);
    }
  }

  Future<SurfaceTextBundle> bootstrap({CancelToken? cancelToken}) => _parsed(
    request('/practice/presentation-texts', cancelToken: cancelToken),
    (v) => SurfaceTextBundle.parseRequired(
      [v],
      bundleIds: {'practice.presentation.v1'},
    ),
  );
  Future<StudentWorkspace> workspace(
    String family,
    String round, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(_base(family, round), cancelToken: cancelToken),
    (v) => StudentWorkspace(v, familyId: family, roundRef: round),
  );
  Future<Object?> currentRequirements(
    String family, {
    CancelToken? cancelToken,
  }) => request(
    '/course-families/${Uri.encodeComponent(studentId(family))}/diploma-requirements',
    cancelToken: cancelToken,
  );
  Future<StudentRequirements> requirements(
    String family,
    String round,
    String version, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/course-families/${Uri.encodeComponent(studentId(family))}/qualification-rounds/${Uri.encodeComponent(studentId(round))}/requirements',
      query: {'requirements_version_ref': studentId(version)},
      cancelToken: cancelToken,
    ),
    (v) => StudentRequirements(
      v,
      familyId: family,
      roundRef: round,
      versionRef: version,
    ),
  );
  Future<StudentTemplate> template(
    String family,
    String round,
    String version,
    String template, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/course-families/${Uri.encodeComponent(studentId(family))}/qualification-rounds/${Uri.encodeComponent(studentId(round))}/practice-materials/${Uri.encodeComponent(template)}',
      query: {'requirements_version_ref': studentId(version)},
      cancelToken: cancelToken,
    ),
    (v) => StudentTemplate(v, familyId: family, templateRef: template),
  );
  Future<StudentContact> contact({CancelToken? cancelToken}) => _parsed(
    request('/practice/profile/contact', cancelToken: cancelToken),
    StudentContact.new,
  );
  Future<StudentLink> link(
    String family,
    String round, {
    CancelToken? cancelToken,
  }) => _parsed(
    request('${_base(family, round)}/links/current', cancelToken: cancelToken),
    (v) => StudentLink(v, familyId: family, roundRef: round),
  );
  Future<StudentSlots> slots(
    String family,
    String round, {
    String? cursor,
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '${_base(family, round)}/slots',
      query: {if (cursor != null) 'cursor': cursor},
      cancelToken: cancelToken,
    ),
    (v) => StudentSlots(v, round),
  );
  Future<StudentBookings> bookings(
    String round, {
    String? cursor,
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/practice/bookings',
      query: {if (cursor != null) 'cursor': cursor},
      cancelToken: cancelToken,
    ),
    (v) => StudentBookings(v, round),
  );
  Future<StudentBooking> booking(
    String booking,
    String round, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/practice/bookings/${Uri.encodeComponent(studentId(booking))}',
      cancelToken: cancelToken,
    ),
    (v) => StudentBooking(studentData(v), round),
  );
  Future<StudentReflection> reflection(
    String booking,
    String round,
    StudentTemplate template, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/practice/bookings/${Uri.encodeComponent(studentId(booking))}/reflection',
      cancelToken: cancelToken,
    ),
    (v) => StudentReflection(
      v,
      bookingRef: booking,
      roundRef: round,
      template: template,
    ),
  );
  Future<StudentCommandReceipt> commandReceipt(
    String id, {
    CancelToken? cancelToken,
  }) => _parsed(
    request(
      '/practice/commands/${Uri.encodeComponent(studentId(id))}',
      cancelToken: cancelToken,
    ),
    (v) => StudentCommandReceipt(v, id),
  );

  StudentCommand _command(
    String path,
    Map<String, Object?> body, {
    String method = 'POST',
  }) {
    final id = studentId(newCommandId());
    return StudentCommand(
      path: path,
      method: method,
      id: id,
      body: {'command_id': id, ...body},
    );
  }

  StudentCommand saveContact(
    StudentContact current,
    String name,
    String phone,
  ) {
    if (studentAction(current.actions, 'save_contact') == null) {
      throw const StudentFailure(denied: true);
    }
    return _command('/practice/profile/contact', {
      'expected_revision': current.revision,
      'provider_given_name': name,
      'phone_number': phone,
    }, method: 'PUT');
  }

  StudentCommand changeLink(
    String family,
    String round,
    StudentLink current, {
    required bool rotate,
  }) {
    if (studentAction(
          current.actions,
          rotate ? 'rotate_link' : 'create_link',
        ) ==
        null) {
      throw const StudentFailure(denied: true);
    }
    return _command('${_base(family, round)}/links', {
      'expected_link_ref': current.ref,
      'mode': rotate ? 'rotate_current' : 'issue_new',
    });
  }

  StudentCommand revokeLink(StudentLink current) {
    if (studentAction(current.actions, 'revoke_link') == null ||
        current.ref == null) {
      throw const StudentFailure(denied: true);
    }
    return _command(
      '/practice/links/${Uri.encodeComponent(current.ref!)}/revoke',
      {},
    );
  }

  StudentCommand createSlot(
    String family,
    String round,
    StudentWorkspace workspace,
    String startsAt,
  ) {
    if (studentAction(workspace.actions, 'create_slot') == null) {
      throw const StudentFailure(denied: true);
    }
    return _command('${_base(family, round)}/slots', {
      'starts_at': startsAt,
      'duration_minutes': workspace.durationMinutes,
    });
  }

  StudentCommand withdrawSlot(StudentSlot slot) {
    if (studentAction(slot.actions, 'withdraw_slot') == null) {
      throw const StudentFailure(denied: true);
    }
    return _command(
      '/practice/slots/${Uri.encodeComponent(slot.ref)}/withdraw',
      {},
    );
  }

  StudentCommand cancelBooking(StudentBooking booking) {
    if (studentAction(booking.actions, 'cancel_booking') == null) {
      throw const StudentFailure(denied: true);
    }
    return _command(
      '/practice/bookings/${Uri.encodeComponent(booking.ref)}/cancel',
      {},
    );
  }

  StudentCommand saveReflection(
    StudentReflection report,
    String? variant,
    Map<String, String?> answers,
  ) {
    if (studentAction(report.actions, 'save_reflection') == null) {
      throw const StudentFailure(denied: true);
    }
    final fields = report.template.fieldsFor(variant);
    final allowed = fields
        .where((f) => f.access == 'editable')
        .map((f) => f.id)
        .toSet();
    if (answers.keys.any((key) => !allowed.contains(key))) {
      throw const StudentFailure(technical: true);
    }
    return _command(
      '/practice/bookings/${Uri.encodeComponent(report.booking)}/reflection/versions',
      {
        'expected_revision': report.revision,
        'template_ref': report.template.ref,
        if (report.template.v2) 'variant_id': variant,
        'answers': Map<String, String?>.unmodifiable(answers),
      },
    );
  }

  Future<Object?> execute(StudentCommand command, {CancelToken? cancelToken}) =>
      request(
        command.path,
        method: command.method,
        body: command.body,
        cancelToken: cancelToken,
      );
}
