
import 'package:flutter/foundation.dart';

String formatSekFromOre(int amountOre) {
  final abs = amountOre.abs();
  final kronor = abs ~/ 100;
  final ore = abs % 100;
  final sign = amountOre < 0 ? '-' : '';
  return '$sign$kronor.${ore.toString().padLeft(2, '0')} kr';
}

String formatSekInputFromOre(int amountOre) {
  if (amountOre % 100 == 0) {
    return (amountOre ~/ 100).toString();
  }
  final abs = amountOre.abs();
  final kronor = abs ~/ 100;
  final ore = abs % 100;
  final sign = amountOre < 0 ? '-' : '';
  return '$sign$kronor.${ore.toString().padLeft(2, '0')}';
}

int? parseSekInputToOre(String raw) {
  final normalized = raw.trim().replaceAll(' ', '').replaceAll(',', '.');
  if (normalized.isEmpty) return null;

  final match = RegExp(
    r'^([0-9]+)(?:[.]([0-9]{0,2}))?$',
  ).firstMatch(normalized);
  if (match == null) return null;

  final kronor = int.tryParse(match.group(1) ?? '');
  if (kronor == null) return null;

  final decimals = match.group(2) ?? '';
  final ore = decimals.isEmpty ? 0 : int.parse(decimals.padRight(2, '0'));
  return kronor * 100 + ore;
}

String formatLearnerSekFromOre(int amountOre) {
  final abs = amountOre.abs();
  final digits = (abs ~/ 100).toString();
  final ore = abs % 100;
  final grouped = StringBuffer();
  for (var index = 0; index < digits.length; index += 1) {
    if (index > 0 && (digits.length - index) % 3 == 0) grouped.write(' ');
    grouped.write(digits[index]);
  }
  final sign = amountOre < 0 ? '-' : '';
  final fraction = ore == 0 ? '' : ',${ore.toString().padLeft(2, '0')}';
  return '$sign$grouped$fraction kr';
}

String formatCoursePriceFromOre({
  required int amountOre,
  String? debugContext,
}) {
  if (amountOre > 0 && amountOre < 1000 && kDebugMode) {
    final ctx = debugContext == null ? '' : ' ($debugContext)';
    debugPrint(
      '[pricing] Suspicious course price: $amountOre öre (< 10 kr)$ctx. '
      'Possible /100 unit conversion bug.',
    );
  }
  return formatLearnerSekFromOre(amountOre);
}
