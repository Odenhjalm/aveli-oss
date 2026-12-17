import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/data/models/service.dart';

class ServicesRepository {
  const ServicesRepository(ApiClient _);

  Future<List<Service>> activeServices() async {
    return const <Service>[];
  }
}

final servicesRepositoryProvider = Provider<ServicesRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return ServicesRepository(client);
});
