import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'campaign_attribution_bridge.dart';

typedef CampaignPost =
    Future<void> Function(String path, Map<String, Object?> body);

class CampaignAttribution {
  CampaignAttribution({
    required this.bridge,
    required this.post,
    required this.delete,
  });

  final CampaignAttributionBridge bridge;
  final CampaignPost post;
  final CampaignPost delete;
  String? _token;
  int _epoch = 0;
  Future<void>? _arrival;
  bool _granted = false;

  String? get registrationToken => _granted ? _token : null;

  void grant() {
    _granted = true;
    final payload = bridge.grant();
    final token = payload?['token'];
    if (payload == null || token is! String) {
      _epoch++;
      _token = null;
      _arrival = null;
      return;
    }
    if (token == _token) return;
    _token = token;
    _arrival = _quietPost('/api/marketing/attribution-visit', payload);
  }

  Future<void> _quietPost(String path, Map<String, Object?> body) async {
    try {
      await post(path, body).timeout(const Duration(seconds: 3));
    } catch (_) {}
  }

  Future<void> register() async {
    if (!_granted || _token == null) return;
    final epoch = _epoch;
    final token = _token;
    await _arrival;
    if (!_granted || epoch != _epoch) return;
    await _quietPost('/api/marketing/attribution-registration', {
      'token': token,
      'consent_version': ConsentService.consentVersion,
    });
  }

  Future<void> revoke() async {
    final token = _token ?? bridge.clear();
    clear();
    try {
      await delete('/api/marketing/attribution', {
        if (token != null) 'token': token,
      }).timeout(const Duration(seconds: 3));
    } catch (_) {}
  }

  void clear() {
    _epoch++;
    _granted = false;
    _token = null;
    _arrival = null;
    bridge.clear();
  }
}

final campaignAttributionProvider = Provider<CampaignAttribution>((ref) {
  final api = ref.read(apiClientProvider);
  return CampaignAttribution(
    bridge: CampaignAttributionBridge(),
    post: (path, body) async {
      await api.post<dynamic>(path, body: body);
    },
    delete: (path, body) async {
      await api.delete<dynamic>(path, body: body);
    },
  );
});
