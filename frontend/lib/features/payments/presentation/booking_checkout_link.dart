import 'package:url_launcher/url_launcher_string.dart';

Future<bool> Function(String url) bookingCheckoutLauncher = (url) =>
    launchUrlString(url, webOnlyWindowName: '_self');

String formatKr(int ore) {
  final kr = ore ~/ 100;
  final s = '$kr'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => ' ');
  return '$s kr';
}
