import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/admin/data/operator_workload_registry.dart';
import 'package:aveli/features/community/application/community_providers.dart';

final adminObservatoriumProvider =
    AutoDisposeFutureProvider.family<CanonicalAdminView, String>((
      ref,
      flowId,
    ) async {
      final adminRepository = ref.watch(adminRepositoryProvider);
      try {
        return await adminRepository.fetchCanonicalObservatory(flowId);
      } catch (error, stackTrace) {
        throw AppFailure.from(error, stackTrace);
      }
    });

final operatorWorkloadRegistryProvider =
    AutoDisposeFutureProvider<OperatorWorkloadRegistry>((ref) async {
      final adminRepository = ref.watch(adminRepositoryProvider);
      try {
        return await adminRepository.fetchOperatorWorkloadRegistry();
      } catch (error, stackTrace) {
        throw AppFailure.from(error, stackTrace);
      }
    });

final operatorPanelRouteProvider =
    AutoDisposeFutureProvider.family<Map<String, dynamic>, String>((
      ref,
      routePath,
    ) async {
      final adminRepository = ref.watch(adminRepositoryProvider);
      try {
        return await adminRepository.fetchOperatorPanelRoute(routePath);
      } catch (error, stackTrace) {
        throw AppFailure.from(error, stackTrace);
      }
    });
