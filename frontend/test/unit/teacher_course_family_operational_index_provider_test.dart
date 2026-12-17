import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/observability/teacher_course_family_operational_index_observability.dart';

void main() {
  setUp(() {
    AveliObservability.initBootTrace(bootId: 'tcrm10-test');
  });

  test('repository preserves backend order and exact A/B/C meaning', () async {
    final harness = await _Harness.create(_successfulResponse);

    final payload = await harness.repository.fetch();

    expect(payload.items.map((item) => item.name), <String>[
      'Alpha',
      'Beta',
      'Gamma',
    ]);
    expect(
      payload.items.map((item) => item.operationalState),
      <TeacherCourseFamilyOperationalState>[
        TeacherCourseFamilyOperationalState.existingClassroom,
        TeacherCourseFamilyOperationalState.noCurrentClassroom,
        TeacherCourseFamilyOperationalState.unavailable,
      ],
    );
    final open = payload.items[0].action;
    expect(open, isA<OpenTeacherClassroomAction>());
    expect(
      (open! as OpenTeacherClassroomAction).classroomId,
      payload.items[0].classroomId,
    );
    final activate = payload.items[1].action;
    expect(activate, isA<ActivateTeacherClassroomAction>());
    expect(
      (activate! as ActivateTeacherClassroomAction).courseFamilyId,
      payload.items[1].courseFamilyId,
    );
    expect(payload.items[2].classroomId, isNull);
    expect(payload.items[2].action, isNull);
    expect(harness.adapter.paths, <String>[
      '/studio/course-family-operational-index',
    ]);
  });

  test('provider exposes only the dedicated repository result', () async {
    final harness = await _Harness.create(_successfulResponse);
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            generation: 1,
          ),
        ),
        teacherCourseFamilyOperationalIndexRepositoryProvider.overrideWithValue(
          harness.repository,
        ),
      ],
    );
    addTearDown(container.dispose);

    final payload = await container.read(
      teacherCourseFamilyOperationalIndexProvider.future,
    );

    expect(payload.items, hasLength(3));
    expect(harness.adapter.paths, <String>[
      '/studio/course-family-operational-index',
    ]);
    final events = _tcrmEvents();
    expect(
      events.map((event) => event['event_name']),
      containsAll(<String>[
        'tcrm.provider_resolution_started',
        'tcrm.transport_request_started',
        'tcrm.transport_response_received',
        'tcrm.projection_consumption_completed',
        'tcrm.provider_resolution_completed',
      ]),
    );
    final transport = events.firstWhere(
      (event) => event['event_name'] == 'tcrm.transport_response_received',
    );
    expect(transport['request_id'], isNotNull);
    expect(transport['correlation_id'], isNotNull);
    final data = transport['data']! as Map<String, Object?>;
    expect(data['status_class'], '2xx');
    expect(data['received_item_count'], isNull);
    expect(
      events.map((event) => event.toString()).join('\n'),
      isNot(contains('Alpha')),
    );
  });

  test(
    'decode failure records the earliest safe presentation boundary',
    () async {
      final malformed = _successfulPayload()..remove('items');
      final harness = await _Harness.create(
        (_) => _jsonResponse(statusCode: 200, body: malformed),
      );
      final context = TeacherCourseFamilyOperationalIndexObservabilityContext()
        ..beginRequest();

      await expectLater(
        harness.repository.fetch(observability: context),
        throwsFormatException,
      );

      expect(context.earliestFailureBoundary, 'projection_consumption');
      final failure = _tcrmEvents().firstWhere(
        (event) => event['event_name'] == 'tcrm.projection_consumption_failed',
      );
      final data = failure['data']! as Map<String, Object?>;
      expect(data['failure_class'], 'invalid_projection_contract');
      expect(data['earliest_failure_boundary'], 'projection_consumption');
      expect(data.keys, isNot(contains('payload')));
      expect(data.keys, isNot(contains('error')));
    },
  );

  test('auth session generation change forces a new canonical read', () async {
    final harness = await _Harness.create(_successfulResponse);
    final sessionScope = StateProvider<AuthSessionScope>(
      (ref) => const AuthSessionScope.authenticated(
        userId: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        generation: 1,
      ),
    );
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWith((ref) => ref.watch(sessionScope)),
        teacherCourseFamilyOperationalIndexRepositoryProvider.overrideWithValue(
          harness.repository,
        ),
      ],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(
      teacherCourseFamilyOperationalIndexProvider,
      (_, _) {},
      fireImmediately: true,
    );
    addTearDown(subscription.close);

    await container.read(teacherCourseFamilyOperationalIndexProvider.future);
    container
        .read(sessionScope.notifier)
        .state = const AuthSessionScope.authenticated(
      userId: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
      generation: 2,
    );
    await container.read(teacherCourseFamilyOperationalIndexProvider.future);

    expect(harness.adapter.paths, <String>[
      '/studio/course-family-operational-index',
      '/studio/course-family-operational-index',
    ]);
  });

  test('unsupported state fails decode instead of deriving a fallback', () {
    final response = _successfulPayload();
    (response['items']! as List<Object?>)[0] = <String, Object?>{
      ...((response['items']! as List<Object?>)[0]! as Map<String, Object?>),
      'operational_state': 'invented_state',
    };

    expect(
      () => TeacherCourseFamilyOperationalIndexPayload.fromResponse(response),
      throwsFormatException,
    );
  });

  test('State C rejects Classroom identity or action', () {
    final response = _successfulPayload();
    (response['items']! as List<Object?>)[2] = <String, Object?>{
      ...((response['items']! as List<Object?>)[2]! as Map<String, Object?>),
      'action': <String, Object?>{
        'type': 'activate_classroom',
        'course_family_id': '33333333-3333-3333-3333-333333333333',
      },
    };

    expect(
      () => TeacherCourseFamilyOperationalIndexPayload.fromResponse(response),
      throwsFormatException,
    );
  });

  test('duplicate Course Family identity fails instead of deduplicating', () {
    final response = _successfulPayload();
    final items = response['items']! as List<Object?>;
    items[2] = <String, Object?>{
      ...(items[2]! as Map<String, Object?>),
      'course_family_id': '11111111-1111-1111-1111-111111111111',
    };

    expect(
      () => TeacherCourseFamilyOperationalIndexPayload.fromResponse(response),
      throwsFormatException,
    );
  });

  test('transport failure propagates without Home fallback', () async {
    final harness = await _Harness.create(
      (_) => _jsonResponse(
        statusCode: 503,
        body: <String, Object?>{'detail': 'source_unavailable'},
      ),
    );

    await expectLater(harness.repository.fetch(), throwsA(isA<DioException>()));
  });

  test('consumer boundary has no Home or presentation coupling', () {
    final dataSource = File(
      'lib/features/studio/data/teacher_course_family_operational_index.dart',
    ).readAsStringSync();
    final providerSource = File(
      'lib/features/studio/application/teacher_course_family_operational_index_provider.dart',
    ).readAsStringSync();
    final observabilitySource = File(
      'lib/features/studio/observability/teacher_course_family_operational_index_observability.dart',
    ).readAsStringSync();
    final source = '$dataSource\n$providerSource\n$observabilitySource'
        .toLowerCase();

    for (final forbidden in <String>[
      'features/home',
      'homeentryview',
      'home_entry',
      'homeclassroom',
      'invalidate(',
      '.sort(',
      'deduplicate',
      'widget',
      'navigator',
      'go_router',
      'home_render',
      'home_trace',
    ]) {
      expect(source, isNot(contains(forbidden)));
    }
  });
}

Map<String, Object?> _successfulPayload() {
  return <String, Object?>{
    'items': <Object?>[
      <String, Object?>{
        'course_family_id': '11111111-1111-1111-1111-111111111111',
        'name': 'Alpha',
        'course_count': 2,
        'operational_state': 'existing_classroom',
        'classroom_id': 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        'action': <String, Object?>{
          'type': 'open_classroom',
          'classroom_id': 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        },
      },
      <String, Object?>{
        'course_family_id': '22222222-2222-2222-2222-222222222222',
        'name': 'Beta',
        'course_count': 0,
        'operational_state': 'no_current_classroom',
        'classroom_id': null,
        'action': <String, Object?>{
          'type': 'activate_classroom',
          'course_family_id': '22222222-2222-2222-2222-222222222222',
        },
      },
      <String, Object?>{
        'course_family_id': '33333333-3333-3333-3333-333333333333',
        'name': 'Gamma',
        'course_count': 1,
        'operational_state': 'unavailable',
        'classroom_id': null,
        'action': null,
      },
    ],
  };
}

ResponseBody _successfulResponse(RequestOptions _) =>
    _jsonResponse(statusCode: 200, body: _successfulPayload());

List<Map<String, Object?>> _tcrmEvents() => AveliObservability.eventsSnapshot()
    .where((event) => (event['event_name'] as String).startsWith('tcrm.'))
    .toList(growable: false);

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, Object?> body,
}) {
  return ResponseBody.fromString(
    jsonEncode(body),
    statusCode,
    headers: <String, List<String>>{
      Headers.contentTypeHeader: <String>[Headers.jsonContentType],
    },
  );
}

final class _Harness {
  const _Harness({required this.repository, required this.adapter});

  final TeacherCourseFamilyOperationalIndexRepository repository;
  final _RecordingAdapter adapter;

  static Future<_Harness> create(
    ResponseBody Function(RequestOptions options) handler,
  ) async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: 'access-token',
      refreshToken: 'refresh',
    );
    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter(handler);
    client.raw.httpClientAdapter = adapter;
    return _Harness(
      repository: TeacherCourseFamilyOperationalIndexRepository(client: client),
      adapter: adapter,
    );
  }
}

final class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<String> paths = <String>[];

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    paths.add(options.path);
    return _handler(options);
  }
}

final class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async => Map<String, String>.from(_values);

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async => _values[key];

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
    } else {
      _values[key] = value;
    }
  }

  @override
  Future<bool> containsKey({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async => _values.containsKey(key);
}
