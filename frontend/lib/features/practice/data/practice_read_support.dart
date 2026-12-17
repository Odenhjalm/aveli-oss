import 'package:dio/dio.dart';
import 'package:aveli/api/api_client.dart'
    show kApiHandleForbiddenLocallyExtraKey;
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';

Map<String, Object?> practiceMap(Object? value) {
  if (value is! Map) throw StateError('Invalid practice projection');
  return Map<String, Object?>.from(value);
}

String practiceString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Invalid practice text');
  }
  return value;
}

String? practiceNullableString(Object? value) {
  if (value != null && value is! String) {
    throw StateError('Invalid private field');
  }
  return value as String?;
}

List<Object?> practiceList(Object? value) {
  if (value is! List) throw StateError('Invalid practice collection');
  return List<Object?>.from(value);
}

bool practiceBool(Object? value) {
  if (value is! bool) throw StateError('Invalid practice flag');
  return value;
}

void practiceClosed(Map<String, Object?> value, Set<String> keys) {
  if (value.keys.any((k) => !keys.contains(k))) {
    throw StateError('Unexpected private projection field');
  }
}

SurfacePresentation practicePresentation(
  Object? value, {
  Set<String> requiredFields = const {'body'},
}) => SurfacePresentation.fromResponse(value, requiredFields: requiredFields);
String practiceIdentity(Object? name, Object? fallback) => name == null
    ? practicePresentation(fallback).text('body')
    : practiceString(name);

class PracticeReadFailure implements Exception {
  const PracticeReadFailure({this.message, this.technical = false});
  final String? message;
  final bool technical;
  @override
  String toString() => 'PracticeReadFailure';
}

Options practiceReadOptions() => Options(
  headers: const {'Cache-Control': 'no-store'},
  extra: const {kApiHandleForbiddenLocallyExtraKey: true},
);

Future<Object?> practiceGet(
  Dio client,
  String path, {
  Map<String, Object?>? query,
  CancelToken? cancelToken,
}) async {
  try {
    return (await client.get<Object?>(
      path,
      queryParameters: query,
      options: practiceReadOptions(),
      cancelToken: cancelToken,
    )).data;
  } on DioException catch (error) {
    final raw = error.response?.data;
    if (raw is Map && raw['detail'] is Map) {
      try {
        final refusal = SurfaceRefusal.fromResponse(raw['detail']);
        if (refusal.code.startsWith('practice_') && refusal.facts.isEmpty) {
          throw PracticeReadFailure(message: refusal.message);
        }
      } on StateError {
        /* neutral, facts-free failure below */
      }
    }
    throw const PracticeReadFailure();
  }
}

Future<Object?> practicePost(
  Dio client,
  String path,
  Map<String, Object?> body,
) async {
  try {
    return (await client.post<Object?>(
      path,
      data: body,
      options: practiceReadOptions(),
    )).data;
  } on DioException catch (error) {
    final raw = error.response?.data;
    if (raw is Map && raw['detail'] is Map) {
      try {
        final refusal = SurfaceRefusal.fromResponse(raw['detail']);
        if (refusal.code.startsWith('practice_') && refusal.facts.isEmpty) {
          throw PracticeReadFailure(message: refusal.message);
        }
      } on StateError {
        /* neutral, facts-free failure below */
      }
    }
    throw const PracticeReadFailure();
  }
}

Future<SurfaceTextBundle> practiceBootstrap(
  Dio client, {
  CancelToken? cancelToken,
}) async => SurfaceTextBundle.parseRequired(
  [
    await practiceGet(
      client,
      '/practice/presentation-texts',
      cancelToken: cancelToken,
    ),
  ],
  bundleIds: const {'practice.presentation.v1'},
);

SurfaceTextBundle practiceBundle(Object? envelope, String id) =>
    SurfaceTextBundle.parseRequired(
      practiceMap(envelope)['text_bundles'],
      bundleIds: {id},
    );

class PracticeReadField {
  const PracticeReadField({
    required this.id,
    required this.label,
    this.help,
    this.value,
    this.valuePresentation,
  });
  final String id, label;
  final String? help, value, valuePresentation;
}

class PracticeReportContent {
  const PracticeReportContent({
    required this.presentation,
    required this.fields,
    this.variantLabel,
    this.restricted,
  });
  final SurfacePresentation presentation;
  final List<PracticeReadField> fields;
  final String? variantLabel, restricted;
}

const currentHiPracticeTemplates = {
  'c3-reflection:00000000-0000-4000-8000-000000000201:sha256:0859808be27d5fb497e505f3d8f8d08b4c5dca359a405345b52a6ea00627905d',
  'c3-reflection:00000000-0000-4000-8000-000000000202:sha256:789e80a01e62f94e1d9e9058225004e57abe683357e4c402dcdc986533aeac27',
};
