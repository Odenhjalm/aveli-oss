// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:html' as html;

const _key = 'aveli.companyCheckoutOrder';

Future<bool> openCompanyCheckout(
  String orderId,
  String url,
  Future<bool> Function(String) launch,
) async {
  final window = html.window;
  final original = window.location.href;
  final cancelRoute = Uri(
    path: '/booking',
    queryParameters: {'order': orderId, 'avbruten': '1'},
  );
  final fragment = '#$cancelRoute';
  try {
    window.sessionStorage[_key] = orderId;
    window.history.replaceState(window.history.state, '', fragment);
  } on html.DomException {
    return launch(url);
  }
  final restored = window.onPageShow.listen((event) {
    if (event is html.PageTransitionEvent &&
        event.persisted == true &&
        window.location.hash == fragment) {
      window.location.reload();
    }
  });
  var opened = false;
  try {
    opened = await launch(url);
    return opened;
  } finally {
    if (!opened) {
      await restored.cancel();
      window.history.replaceState(window.history.state, '', original);
      forgetCompanyCheckout(orderId);
    }
  }
}

String? cancelledCompanyCheckout(String? order, {required bool cancelled}) {
  final window = html.window;
  if (order == null) return null;
  try {
    if (order != window.sessionStorage[_key]) return null;
  } on html.DomException {
    return null;
  }
  if (cancelled) return order;
  forgetCompanyCheckout(order);
  return null;
}

void forgetCompanyCheckout(String orderId) {
  final storage = html.window.sessionStorage;
  if (storage[_key] == orderId) storage.remove(_key);
}
