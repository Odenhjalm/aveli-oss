import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/practice/data/staff_practice_report.dart';

final staffPracticeReadPostureProvider = Provider<bool>((ref) {
  final config = ref.watch(appConfigProvider);
  return kIsWeb && !config.isIosOrientedRuntime;
});
final studioPracticeReadPostureProvider = Provider<bool>((ref) {
  final config = ref.watch(appConfigProvider);
  return !config.isIosOrientedRuntime && config.teacherToolsEnabled;
});
final staffPracticeReportRepositoryProvider =
    Provider<StaffPracticeReportRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      return StaffPracticeReportRepository(
        client: ref.watch(apiClientProvider).raw,
      );
    });
