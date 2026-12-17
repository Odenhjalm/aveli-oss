import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';

const assessmentPublicPresentationIds = <String, Set<String>>{
  'assessment.studio.v1': {
    'assessment.studio.loading',
    'assessment.studio.load_failed',
    'assessment.studio.save_failed',
    'assessment.studio.retry',
    'assessment.studio.refresh',
  },
  'assessment.operator.v1': {
    'assessment.operator.loading',
    'assessment.operator.load_failed',
    'assessment.operator.command_failed',
    'assessment.operator.retry',
    'assessment.operator.refresh',
  },
  'assessment.learner.v1': {
    'assessment.learner.loading',
    'assessment.learner.load_failed',
    'assessment.learner.start_failed',
    'assessment.learner.result.loading',
    'assessment.learner.result.load_failed',
    'assessment.learner.retry',
    'assessment.learner.refresh',
    'assessment.learner.refused.surface_not_lit',
    'assessment.learner.attempt.cancel_failed',
  },
  'credential.verify.v1': {
    'credential.verify.loading',
    'credential.verify.load_failed',
    'credential.verify.retry',
    'credential.verify.unavailable',
  },
  'credential.v1': {
    'credential.badges.loading',
    'credential.badges.load_failed',
    'credential.badges.retry',
    'credential.badges.visibility.save_failed',
    'credential.badges.visibility.refresh',
  },
  'profile_window.v1': {
    'profile_window.loading',
    'profile_window.load_failed',
    'profile_window.retry',
    'profile_window.close',
    'profile_window.unavailable',
  },
};

SurfaceTextBundle parseAssessmentPresentationTexts(Object? data) {
  if (data is! Map || data.length != 1 || data['text_bundles'] is! List) {
    throw StateError('Invalid assessment presentation bootstrap');
  }
  final bundles = data['text_bundles'] as List;
  final seen = <String>{};
  for (final bundle in bundles) {
    if (bundle is! Map ||
        bundle.keys.toSet().difference({
          'bundle_id',
          'locale',
          'version',
          'hash',
          'texts',
        }).isNotEmpty) {
      throw StateError('Non-neutral presentation bootstrap fields');
    }
    final id = bundle['bundle_id'];
    final values = bundle['texts'];
    final admitted = assessmentPublicPresentationIds[id];
    if (id is! String ||
        admitted == null ||
        !seen.add(id) ||
        values is! Map ||
        values.length != admitted.length ||
        !values.keys.toSet().containsAll(admitted) ||
        bundle['locale'] != 'sv-SE' ||
        bundle['version'] is! String ||
        (bundle['version'] as String).isEmpty ||
        bundle['hash'] is! String ||
        (bundle['hash'] as String).isEmpty) {
      throw StateError(
        'Presentation bootstrap does not match its closed catalog projection',
      );
    }
    for (final value in values.values) {
      if (value is! String ||
          value.trim().isEmpty ||
          value.contains('{') ||
          value.contains('}')) {
        throw StateError(
          'Presentation bootstrap must contain static neutral values',
        );
      }
    }
  }
  if (seen.length != assessmentPublicPresentationIds.length) {
    throw StateError('Incomplete neutral presentation bootstrap');
  }
  return SurfaceTextBundle.parseRequired(
    bundles,
    bundleIds: assessmentPublicPresentationIds.keys.toSet(),
  );
}

final assessmentPresentationTextsProvider = FutureProvider<SurfaceTextBundle>((
  ref,
) async {
  final client = ref.watch(publicContentApiClientProvider);
  final response = await client.raw.get<Object?>(
    ApiPaths.assessmentPresentationTexts,
  );
  return parseAssessmentPresentationTexts(response.data);
});
