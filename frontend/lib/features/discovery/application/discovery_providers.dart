import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';

final discoveryRepositoryProvider = Provider<DiscoveryRepository>((ref) {
  final client = ref.watch(publicContentApiClientProvider);
  return DiscoveryRepository(client: client);
});

final specialOfferPackageViewRepositoryProvider = Provider<DiscoveryRepository>(
  (ref) {
    final session = ref.watch(
      authControllerProvider.select(
        (state) => (
          hasStoredToken: state.hasStoredToken,
          userId: state.sessionUserId,
          generation: state.sessionGeneration,
        ),
      ),
    );
    if (!session.hasStoredToken) {
      return ref.watch(discoveryRepositoryProvider);
    }
    return DiscoveryRepository(client: ref.watch(apiClientProvider));
  },
);

final discoveryFeedProvider =
    FutureProvider.family<DiscoveryFeed, DiscoveryFeedSurface>((ref, surface) {
      final repository = ref.watch(discoveryRepositoryProvider);
      return repository.fetchFeed(surface);
    });

final courseCatalogFeaturedPackagesProvider = FutureProvider<DiscoveryFeed>((
  ref,
) {
  final repository = ref.watch(discoveryRepositoryProvider);
  return repository.fetchCourseCatalogFeaturedPackages();
});

final specialOfferPackageViewProvider =
    FutureProvider.family<SpecialOfferPackageView, String>((
      ref,
      specialOfferId,
    ) {
      final repository = ref.watch(specialOfferPackageViewRepositoryProvider);
      return repository.fetchSpecialOfferPackageView(specialOfferId);
    });
