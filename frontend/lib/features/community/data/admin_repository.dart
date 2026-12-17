import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/admin/data/operator_workload_registry.dart';

class AdminRepository {
  AdminRepository(this._client);

  final ApiClient _client;

  Future<Map<String, dynamic>> fetchSettings() async {
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.adminSettings,
      );
      return Map<String, dynamic>.from(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CanonicalAdminView> fetchCanonicalObservatory(String flowId) async {
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.adminCanonicalObservatory(flowId),
      );
      return CanonicalAdminView.fromJson(Map<String, dynamic>.from(response));
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<OperatorWorkloadRegistry> fetchOperatorWorkloadRegistry() async {
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.adminOperatorWorkloads,
      );
      return OperatorWorkloadRegistry.fromJson(
        Map<String, dynamic>.from(response),
      );
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<Map<String, dynamic>> fetchOperatorPanelRoute(String routePath) async {
    final normalized = routePath.trim();
    if (!_isSafeOperatorPanelRoute(normalized)) {
      throw ValidationFailure(
        message: 'Operatorpanelens rutt är inte tillåten.',
        code: 'operator_panel_route_not_allowed',
      );
    }
    try {
      final response = await _client.get<Map<String, dynamic>>(normalized);
      return Map<String, dynamic>.from(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<void> grantTeacherRole(String userId) async {
    try {
      await _client.post<dynamic>('/admin/tmp/demo');
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<void> revokeTeacherRole(String userId) async {
    try {
      await _client.post<dynamic>('/admin/tmp/demo');
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}

bool _isSafeOperatorPanelRoute(String routePath) {
  if (routePath.isEmpty) return false;
  if (!routePath.startsWith('/')) return false;
  if (routePath.startsWith('//')) return false;
  if (routePath.contains('://')) return false;
  if (routePath.contains('\\')) return false;
  if (routePath.contains('/../') || routePath.endsWith('/..')) return false;
  return routePath.startsWith('/operator/') ||
      routePath.startsWith('/admin/observatory/');
}
