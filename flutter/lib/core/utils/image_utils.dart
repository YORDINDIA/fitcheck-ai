import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_image_compress/flutter_image_compress.dart';

import '../exceptions/app_exceptions.dart';

/// Image utilities for compression, encoding and validation
class ImageUtils {
  ImageUtils._();

  /// Default max dimension for compression
  static const int defaultMaxDimension = 1024;

  /// Default quality for compression
  static const int defaultQuality = 80;

  /// The batch extraction endpoint accepts at most 7 MB of decoded image data.
  static const int maxFileSize = 7 * 1024 * 1024;

  /// Compress an image file
  ///
  /// [file] - The image file to compress
  /// [maxDimension] - Max width/height in pixels
  /// [quality] - JPEG quality (1-100)
  static Future<Uint8List?> compressImage(
    File file, {
    int maxDimension = defaultMaxDimension,
    int quality = defaultQuality,
  }) async {
    try {
      final result = await FlutterImageCompress.compressWithFile(
        file.absolute.path,
        minWidth: maxDimension,
        minHeight: maxDimension,
        quality: quality,
        keepExif: false,
      );
      return result;
    } catch (e) {
      if (kDebugMode) {
        print('Image compression error: $e');
      }
      return null;
    }
  }

  /// Compress and encode an image to base64
  ///
  /// [file] - The image file to process
  /// [maxDimension] - Max width/height in pixels
  /// [quality] - JPEG quality (1-100)
  static Future<String?> compressAndEncode(
    File file, {
    int maxDimension = defaultMaxDimension,
    int quality = defaultQuality,
  }) async {
    final compressed = await compressImage(
      file,
      maxDimension: maxDimension,
      quality: quality,
    );

    if (compressed == null) {
      // Fallback to raw file if compression fails. Never send an over-limit
      // payload: enforce the same cap as validateImage and surface the shared
      // upload exception instead of silently base64-encoding oversized bytes.
      try {
        final bytes = await file.readAsBytes();
        return _encodeBatchImage(bytes);
      } on FileUploadException {
        rethrow;
      } catch (e) {
        if (kDebugMode) {
          print('Failed to read image file: $e');
        }
        return null;
      }
    }

    return _encodeBatchImage(compressed);
  }

  static String _encodeBatchImage(Uint8List bytes) {
    if (bytes.length > maxFileSize) {
      throw FileUploadException.fileTooLarge(maxFileSize ~/ (1024 * 1024));
    }
    return base64Encode(bytes);
  }

  /// Validate an image file
  ///
  /// Returns null if valid, error message if invalid
  static Future<String?> validateImage(File file) async {
    // Check if file exists
    if (!await file.exists()) {
      return 'File does not exist';
    }

    // Check file size
    final size = await file.length();
    if (size > maxFileSize) {
      return 'File too large (max ${maxFileSize ~/ (1024 * 1024)}MB)';
    }

    // Check extension
    final extension = file.path.toLowerCase().split('.').last;
    if (![
      'jpg',
      'jpeg',
      'png',
      'webp',
      'heic',
      'heif',
      'bmp',
      'tif',
      'tiff',
    ].contains(extension)) {
      return 'Unsupported image format';
    }

    return null;
  }

  /// Generate a unique ID for a batch image
  static String generateImageId() {
    return 'img_${DateTime.now().millisecondsSinceEpoch}_${_randomSuffix()}';
  }

  static String _randomSuffix() {
    final random = DateTime.now().microsecond;
    return random.toString().padLeft(6, '0');
  }
}
