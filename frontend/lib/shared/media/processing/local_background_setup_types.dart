class LocalBackgroundSetupStatus {
  const LocalBackgroundSetupStatus({
    this.supported = false,
    this.prepared = false,
    this.selected = false,
    this.busy = false,
    this.device,
    this.reasonCode,
  });

  final bool supported;
  final bool prepared;
  final bool selected;
  final bool busy;
  final String? device;
  final String? reasonCode;
}

abstract interface class LocalBackgroundSetup {
  LocalBackgroundSetupStatus get status;
  Future<void> open();
}

class LocalBackgroundSetupException implements Exception {
  const LocalBackgroundSetupException(this.reasonCode);
  final String reasonCode;
}
