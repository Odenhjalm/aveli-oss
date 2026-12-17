import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

class _Tokens extends Mock implements TokenStorage {}
class _Adapter implements HttpClientAdapter {
  _Adapter(this.timeout);
  final bool timeout;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? stream, Future<void>? cancel) async {
    if (timeout) {
      throw DioException(requestOptions: o, type: DioExceptionType.receiveTimeout);
    }
    return ResponseBody.fromString('{"detail":"denied"}', 403,
      headers: {Headers.contentTypeHeader:['application/json']});
  }
}

void main() {
  const staff = '/practice/report-access/cases/private-case/reports/private-report/revisions/private-revision';
  const teacher = '/studio/course-families/private-family/practice/bookings/private-booking/reflection';
  for (final path in [staff, teacher, '$staff?body=private-answer', '/practice/report-access/broken-private-target', 'https://example.invalid$staff', '/practice%2Freport-access%2Fprivate-target', '//practice/report-access/private-target', '///practice/report-access/private-target', '/operator/practice/quality/private-quality?cursor=private-cursor', '/operator%2Fpractice%2Fquality%2Fprivate-quality']) {
    for (final timeout in [true, false]) {
      test('private path is absent from ${timeout ? "timeout" : "forbidden"} telemetry: $path', () async {
        AveliObservability.resetForTesting();
        final logs = <String>[];
        final oldPrint = debugPrint;
        debugPrint = (String? message, {int? wrapWidth}) { logs.add(message ?? ''); };
        addTearDown(() { debugPrint = oldPrint; });
        final tokens = _Tokens();
        when(tokens.readAccessToken).thenAnswer((_) async => 'synthetic-token');
        final client = ApiClient(baseUrl:'http://127.0.0.1:1', tokenStorage:tokens);
        client.raw.httpClientAdapter = _Adapter(timeout);
        await expectLater(client.get<dynamic>(path), throwsA(isA<DioException>()));
        final observations = '${AveliObservability.eventsSnapshot()} ${logs.join("\n")}';
        expect(observations, isNot(contains('private-')));
        expect(observations, contains(timeout ? 'api' : 'auth_http.forbidden_emit'));
        expect(observations, contains('{'));
      });
    }
  }
  test('public paths keep routing identity but omit query strings', () {
    expect(apiTelemetryPath('/healthz?secret=x'), '/healthz');
    expect(apiTelemetryPath('/practice/presentation-texts'), '/practice/presentation-texts');
    expect(apiTelemetryPath('/%ZZ'), '/unparseable-request');
  });
}
