Future<bool> openCompanyCheckout(
  String orderId,
  String url,
  Future<bool> Function(String) launch,
) => launch(url);

String? cancelledCompanyCheckout(String? order, {required bool cancelled}) =>
    null;

void forgetCompanyCheckout(String orderId) {}
