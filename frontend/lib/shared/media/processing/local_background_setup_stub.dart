import 'local_background_setup_types.dart';

LocalBackgroundSetup createLocalBackgroundSetup() =>
    const _UnavailableLocalBackgroundSetup();

class _UnavailableLocalBackgroundSetup implements LocalBackgroundSetup {
  const _UnavailableLocalBackgroundSetup();
  @override
  LocalBackgroundSetupStatus get status => const LocalBackgroundSetupStatus();
  @override
  Future<void> open() async =>
      throw const LocalBackgroundSetupException('local_setup_unsupported');
}
