#!/usr/bin/env python3

# Copyright (c) 2026 Kreative Software
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import os
import sys

TAG_SIZE_NONE = 0
TAG_SIZE_TWIGGY = 12
TAG_SIZE_SONY = 12
TAG_SIZE_PROFILE = 20
TAG_SIZE_PRIAM = 24

RAW_INTERLEAVED_TAGS_THEN_DATA = 'tdtd'
RAW_INTERLEAVED_DATA_THEN_TAGS = 'dtdt'
RAW_CONTIGUOUS_DATA_THEN_TAGS = 'ddtt'
RAW_CONTIGUOUS_TAGS_THEN_DATA = 'ttdd'
RAW_DATA_ONLY = 'dd'
RAW_TAGS_ONLY = 'tt'

ENCODING_GCR_400K = 0x00
ENCODING_GCR_800K = 0x01
ENCODING_MFM_720K = 0x02
ENCODING_MFM_1440K = 0x03
ENCODING_TWIGGY = 0x54
ENCODING_UNKNOWN = 0x5D

FORMAT_MAC_400K = 0x02
FORMAT_LISA_400K = 0x12
FORMAT_MAC_800K = 0x22
FORMAT_PRODOS_800K = 0x24
FORMAT_TWIGGY = 0x01
FORMAT_UNKNOWN = 0x96

FORMAT_MFM_SS_256 = 0x01
FORMAT_MFM_SS_512 = 0x02
FORMAT_MFM_SS_1024 = 0x04
FORMAT_MFM_SS_2048 = 0x08
FORMAT_MFM_SS_4096 = 0x10

FORMAT_MFM_DS_256 = 0x21
FORMAT_MFM_DS_512 = 0x22
FORMAT_MFM_DS_1024 = 0x24
FORMAT_MFM_DS_2048 = 0x28
FORMAT_MFM_DS_4096 = 0x30

INTERLEAVE_RAW_TO_LISAEM = [0,5,10,15,4,9,14,3,8,13,2,7,12,1,6,11]
INTERLEAVE_LISAEM_TO_RAW = [0,13,10,7,4,1,14,11,8,5,2,15,12,9,6,3]

def getUint32(data, i):
	return (data[i] << 24) | (data[i+1] << 16) | (data[i+2] << 8) | data[i+3]

def getUint24(data, i):
	return (data[i] << 16) | (data[i+1] << 8) | data[i+2]

def getUint16(data, i):
	return (data[i] << 8) | data[i+1]

def encodeUint32(v):
	return bytes(((v >> s) & 0xFF) for s in [24, 16, 8, 0])

def encodeUint24(v):
	return bytes(((v >> s) & 0xFF) for s in [16, 8, 0])

def encodeUint16(v):
	return bytes(((v >> s) & 0xFF) for s in [8, 0])

def checksum(data, offset, length, acc=0):
	while length > 0:
		acc += (data[offset] << 8) | data[offset + 1]
		acc = ((acc >> 1) & 0x7FFFFFFF) | ((acc & 1) << 31)
		offset += 2
		length -= 2
	return acc

class DC42:
	def clear(self, sectorCount, sectorSize=512, tagSize=0):
		self.sectorCount = sectorCount
		self.sectorSize = sectorSize
		self.tagSize = tagSize
		self.sectors = [(b'\x00' * sectorSize) for i in range(sectorCount)]
		self.tags = [(b'\x00' * tagSize) for i in range(sectorCount)]
		self.update(withChecksum=False)

	def update(self, withChecksum=True):
		self.name = self.getMacintoshDiskName('-not a Macintosh disk-')
		self.dataLength = self.sectorCount * self.sectorSize
		self.tagsLength = self.sectorCount * self.tagSize
		self.dataChecksum = self.calculateDataChecksum() if withChecksum else 0
		self.tagsChecksum = self.calculateTagsChecksum() if withChecksum else 0
		self.encoding = self.guessEncoding()
		self.format = self.guessFormat()

	def read(self, path, sectorSize=512):
		with open(path, 'rb') as f:
			# Read and check header
			header = f.read(0x54)
			magic = header[0x52:0x54]
			if magic != b'\x01\x00':
				raise ValueError('Not a DiskCopy 4.2 image')
			nameLength = header[0]
			if nameLength < 1 or nameLength > 63:
				raise ValueError('Not a DiskCopy 4.2 image')
			dataLength = getUint32(header, 0x40)
			if dataLength < 1:
				raise ValueError('Not a DiskCopy 4.2 image')
			tagsLength = getUint32(header, 0x44)
			if tagsLength > dataLength:
				raise ValueError('Not a DiskCopy 4.2 image')
			# Calculate and check sizes
			sectorCount = dataLength // sectorSize
			tagSize = tagsLength // sectorCount
			if dataLength != sectorCount * sectorSize:
				raise ValueError('Not a DiskCopy 4.2 image')
			if tagsLength != sectorCount * tagSize:
				raise ValueError('Not a DiskCopy 4.2 image')
			# Read data
			sectors = [f.read(sectorSize) for i in range(sectorCount)]
			tags = [f.read(tagSize) for i in range(sectorCount)]
			# Initialize object
			self.name = header[1:1+nameLength].decode('MacRoman')
			self.dataLength = dataLength
			self.tagsLength = tagsLength
			self.dataChecksum = getUint32(header, 0x48)
			self.tagsChecksum = getUint32(header, 0x4C)
			self.encoding = header[0x50]
			self.format = header[0x51]
			self.sectorCount = sectorCount
			self.sectorSize = sectorSize
			self.tagSize = tagSize
			self.sectors = sectors
			self.tags = tags

	def write(self, path):
		nameBytes = self.name.encode('MacRoman')
		nameLength = min(len(nameBytes), 63)
		namePadding = b'\x00' * (63 - nameLength)
		header = bytes([nameLength]) + nameBytes[0:nameLength] + namePadding
		header += encodeUint32(self.dataLength) + encodeUint32(self.tagsLength)
		header += encodeUint32(self.dataChecksum) + encodeUint32(self.tagsChecksum)
		header += bytes([self.encoding, self.format, 1, 0])
		assert len(header) == 0x54
		with open(path, 'wb') as f:
			f.write(header)
			for sector in self.sectors:
				f.write(sector)
			for tag in self.tags:
				f.write(tag)

	def readBLU(self, path, sectorSize=512):
		with open(path, 'rb') as f:
			# Read and check header
			header = f.read(sectorSize)
			sectorCount = getUint24(header, 0x12)
			if sectorCount < 1:
				raise ValueError('Not a BLU image')
			sectorAndTagSize = getUint16(header, 0x15)
			if sectorAndTagSize < sectorSize:
				raise ValueError('Not a BLU image')
			tagSize = sectorAndTagSize - sectorSize
			if tagSize > sectorSize:
				raise ValueError('Not a BLU image')
			f.read(tagSize)
			# Read data
			sectors = []
			tags = []
			for i in range(sectorCount):
				sectors.append(f.read(sectorSize))
				tags.append(f.read(tagSize))
			# Initialize object
			self.sectorCount = sectorCount
			self.sectorSize = sectorSize
			self.tagSize = tagSize
			self.sectors = sectors
			self.tags = tags
			self.update(withChecksum=True)

	def writeBLU(self, path, deviceName=None, deviceType=None):
		if deviceName is None:
			if self.sectorCount == 142460:
				deviceName = 'PRIAMDTATOWER'
			elif self.sectorCount == 19456:
				deviceName = 'PROFILE 10'
			elif self.sectorCount == 9728:
				deviceName = 'PROFILE'
			else:
				deviceName = 'UNKNOWN'
		if deviceType is None:
			if deviceName.upper().startswith('PRIAM'):
				deviceType = 0x00FF00
			elif deviceName.upper().startswith('WIDGET'):
				deviceType = 0x000100
			else:
				deviceType = 0x000000
		nameBytes = deviceName.encode('MacRoman')
		nameLength = min(len(nameBytes), 13)
		namePadding = b' ' * (13 - nameLength)
		tagBytes = b'RebeccaRGB/mooftools'
		tagLength = min(len(tagBytes), self.tagSize)
		tagPadding = b' ' * (self.tagSize - tagLength)
		header = nameBytes[0:nameLength] + namePadding
		header += encodeUint24(deviceType) + b'\x00\x00'
		header += encodeUint24(self.sectorCount)
		header += encodeUint16(self.sectorSize + self.tagSize)
		header += b'\x00' * (self.sectorSize - 0x17)
		header += tagBytes[0:tagLength] + tagPadding
		assert len(header) == self.sectorSize + self.tagSize
		with open(path, 'wb') as f:
			f.write(header)
			for i in range(self.sectorCount):
				f.write(self.sectors[i])
				f.write(self.tags[i])

	def readRaw(self, path, order='tdtd', sectorSize=512, tagSize=0):
		# Calculate sizes
		totalLength = os.path.getsize(path)
		sectorCount = totalLength // (sectorSize + tagSize)
		sectors = []
		tags = []
		# Read data
		if order == 'tdtd':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					tags.append(f.read(tagSize))
					sectors.append(f.read(sectorSize))
		elif order == 'dtdt':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					sectors.append(f.read(sectorSize))
					tags.append(f.read(tagSize))
		elif order == 'dtxdtx':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					sectors.append(f.read(sectorSize))
					tags.append(f.read(tagSize))
					f.read(sectorSize - tagSize)
		elif order == 'tdxtdx':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					tags.append(f.read(tagSize))
					sectors.append(f.read(sectorSize))
					f.read(sectorSize - tagSize)
		elif order == 'txdtxd':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					tags.append(f.read(tagSize))
					f.read(sectorSize - tagSize)
					sectors.append(f.read(sectorSize))
		elif order == 'dxtdxt':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					sectors.append(f.read(sectorSize))
					f.read(sectorSize - tagSize)
					tags.append(f.read(tagSize))
		elif order == 'xtdxtd':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					f.read(sectorSize - tagSize)
					tags.append(f.read(tagSize))
					sectors.append(f.read(sectorSize))
		elif order == 'xdtxdt':
			with open(path, 'rb') as f:
				for i in range(sectorCount):
					f.read(sectorSize - tagSize)
					sectors.append(f.read(sectorSize))
					tags.append(f.read(tagSize))
		elif order == 'ddtt':
			with open(path, 'rb') as f:
				sectors = [f.read(sectorSize) for i in range(sectorCount)]
				tags = [f.read(tagSize) for i in range(sectorCount)]
		elif order == 'ttdd':
			with open(path, 'rb') as f:
				tags = [f.read(tagSize) for i in range(sectorCount)]
				sectors = [f.read(sectorSize) for i in range(sectorCount)]
		elif order == 'ddtxtx':
			with open(path, 'rb') as f:
				sectors = [f.read(sectorSize) for i in range(sectorCount)]
				tags = [f.read(sectorSize)[0:tagSize] for i in range(sectorCount)]
		elif order == 'txtxdd':
			with open(path, 'rb') as f:
				tags = [f.read(sectorSize)[0:tagSize] for i in range(sectorCount)]
				sectors = [f.read(sectorSize) for i in range(sectorCount)]
		elif order == 'dd':
			with open(path, 'rb') as f:
				sectors = [f.read(sectorSize) for i in range(sectorCount)]
				tags = [(b'\x00' * tagSize) for i in range(sectorCount)]
		elif order == 'tt':
			with open(path, 'rb') as f:
				tags = [f.read(tagSize) for i in range(sectorCount)]
				sectors = [(b'\x00' * sectorSize) for i in range(sectorCount)]
		elif order == 'txtx':
			with open(path, 'rb') as f:
				tags = [f.read(sectorSize)[0:tagSize] for i in range(sectorCount)]
				sectors = [(b'\x00' * sectorSize) for i in range(sectorCount)]
		else:
			raise ValueError('Order %s not supported' % order)
		# Initialize object
		self.sectorCount = sectorCount
		self.sectorSize = sectorSize
		self.tagSize = tagSize
		self.sectors = sectors
		self.tags = tags
		self.update(withChecksum=True)

	def writeRaw(self, path, order='tdtd'):
		if order == 'tdtd':
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.tags[i])
					f.write(self.sectors[i])
		elif order == 'dtdt':
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.sectors[i])
					f.write(self.tags[i])
		elif order == 'dtxdtx':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.sectors[i])
					f.write(self.tags[i])
					f.write(padding)
		elif order == 'tdxtdx':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.tags[i])
					f.write(self.sectors[i])
					f.write(padding)
		elif order == 'txdtxd':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.tags[i])
					f.write(padding)
					f.write(self.sectors[i])
		elif order == 'dxtdxt':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(self.sectors[i])
					f.write(padding)
					f.write(self.tags[i])
		elif order == 'xtdxtd':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(padding)
					f.write(self.tags[i])
					f.write(self.sectors[i])
		elif order == 'xdtxdt':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for i in range(self.sectorCount):
					f.write(padding)
					f.write(self.sectors[i])
					f.write(self.tags[i])
		elif order == 'ddtt':
			with open(path, 'wb') as f:
				for sector in self.sectors:
					f.write(sector)
				for tag in self.tags:
					f.write(tag)
		elif order == 'ttdd':
			with open(path, 'wb') as f:
				for tag in self.tags:
					f.write(tag)
				for sector in self.sectors:
					f.write(sector)
		elif order == 'ddtxtx':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for sector in self.sectors:
					f.write(sector)
				for tag in self.tags:
					f.write(tag)
					f.write(padding)
		elif order == 'txtxdd':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for tag in self.tags:
					f.write(tag)
					f.write(padding)
				for sector in self.sectors:
					f.write(sector)
		elif order == 'dd':
			with open(path, 'wb') as f:
				for sector in self.sectors:
					f.write(sector)
		elif order == 'tt':
			with open(path, 'wb') as f:
				for tag in self.tags:
					f.write(tag)
		elif order == 'txtx':
			padding = b'\x00' * (self.sectorSize - self.tagSize)
			with open(path, 'wb') as f:
				for tag in self.tags:
					f.write(tag)
					f.write(padding)
		else:
			raise ValueError('Order %s not supported' % order)

	def calculateDataChecksum(self):
		acc = 0
		for sector in self.sectors:
			acc = checksum(sector, 0, len(sector), acc)
		return acc

	def calculateTagsChecksum(self):
		acc = 0
		# DiskCopy 4.2 does not include the first sector in the tag checksum.
		for tag in self.tags[1:]:
			acc = checksum(tag, 0, len(tag), acc)
		return acc

	def getMacintoshDiskName(self, nonMacintoshDiskName=None):
		if len(self.sectors) > 2:
			mdbMagic = self.sectors[2][0:2]
			# 0xD2D7 => MFS; 0x4244 ('BD') => HFS
			if mdbMagic == b'\xD2\xD7' or mdbMagic == b'BD':
				nameLength = self.sectors[2][36]
				if nameLength > 0 and nameLength < 28:
					return self.sectors[2][37:37+nameLength].decode('MacRoman')
		return nonMacintoshDiskName

	def guessEncoding(self):
		if len(self.sectors) == 800:
			return 0x00 # GCR CLV SS DD (400K)
		if len(self.sectors) == 1600:
			return 0x01 # GCR CLV DS DD (800K)
		if len(self.sectors) == 1440:
			return 0x02 # MFM CAV DS DD (720K)
		if len(self.sectors) == 2880:
			return 0x03 # MFM CAV DS HD (1440K)
		if len(self.sectors) == 1702:
			return 0x54 # Twiggy
		return 0x5D

	def guessFormat(self):
		if len(self.sectors) == 800:
			# 0x02 => Macintosh 400K; 0x12 => Lisa 400K
			return 0x02 if self.getMacintoshDiskName() is not None else 0x12
		if len(self.sectors) == 1600:
			# 0x22 => Macintosh 800K; 0x24 => ProDOS 800K
			return 0x22 if self.getMacintoshDiskName() is not None else 0x24
		if len(self.sectors) == 1440:
			# 0x22 => Double-Sided MFM with 512 Byte Sectors
			return 0x22
		if len(self.sectors) == 2880:
			# 0x22 => Double-Sided MFM with 512 Byte Sectors
			return 0x22
		if len(self.sectors) == 1702:
			# 0x01 => Twiggy
			return 0x01
		return 0x96

	def interleave(self, offsets):
		if sorted(offsets) != list(range(len(offsets))):
			raise ValueError('Not a complete mapping')
		def reindex(i):
			r = i % len(offsets)
			return i - r + offsets[r]
		self.sectors = [self.sectors[reindex(i)] for i in range(len(self.sectors))]
		self.tags = [self.tags[reindex(i)] for i in range(len(self.tags))]

	def verify(self, outputPrefix=None):
		dataChecksum = self.calculateDataChecksum()
		tagsChecksum = self.calculateTagsChecksum()
		dataOK = (self.dataChecksum == dataChecksum)
		tagsOK = (self.tagsChecksum == tagsChecksum)
		if outputPrefix is not None:
			print('%sData Checksum: %08X Calculated: %08X %s' % (outputPrefix,
				self.dataChecksum, dataChecksum, 'OK' if dataOK else 'MISMATCH'))
			print('%sTags Checksum: %08X Calculated: %08X %s' % (outputPrefix,
				self.tagsChecksum, tagsChecksum, 'OK' if tagsOK else 'MISMATCH'))
		return dataOK and tagsOK

	def print(self, prefix='', verify=False):
		print('%sName: %s' % (prefix, self.name))
		print('%sData Length: %08X' % (prefix, self.dataLength))
		print('%sTags Length: %08X' % (prefix, self.tagsLength))
		if verify:
			self.verify(prefix)
		else:
			print('%sData Checksum: %08X' % (prefix, self.dataChecksum))
			print('%sTags Checksum: %08X' % (prefix, self.tagsChecksum))
		print('%sEncoding: %02X' % (prefix, self.encoding))
		print('%sFormat: %02X' % (prefix, self.format))
		print('%sSector Count: %d' % (prefix, self.sectorCount))
		print('%sSector Size: %d' % (prefix, self.sectorSize))
		print('%sTag Size: %d' % (prefix, self.tagSize))

# ----------------------------------- Main ----------------------------------- #

def printOptions():
	print('dc42.py - Verify, create, and convert DiskCopy 4.2 disk images.')
	print('')
	print('Usage:')
	print('  dc42.py [-i|--info] [-v|--verify] <input-files>')
	print('  dc42.py -c <sector-count> [-s <sector-size>] [-t <tag-size>] \\')
	print('          [-w <output-format>] [-n|--dry-run] <output-files>')
	print('  dc42.py -x [-r <input-format>] [-s <sector-size>] [-t <tag-size>] \\')
	print('          [-d <interleave>] [-e <interleave>] [-w <output-format>] \\')
	print('          [-o <output-spec>] [-n|--dry-run] <input-files>')
	print('')
	print('Options:')
	print('  -i, --info')
	print('      Print DiskCopy 4.2 header information.')
	print('  -v, --verify')
	print('      Print and verify DiskCopy 4.2 checksum.')
	print('  -x, --convert')
	print('      Convert between disk image formats.')
	print('  -c, --create <sector-count>')
	print('      Create a new image with <sector-count> blank sectors.')
	print('  -r, --read-format <format>')
	print('      Specify format of input files. Default: dc42')
	print('  -s, --sector-size <bytes>')
	print('      Specify size of sector data in bytes. Default: 512')
	print('  -t, --tag-size <bytes>')
	print('      Specify size of tag data in bytes. Default: 0')
	print('  -d, --deinterleave <interleave>')
	print('      Deinterleave sectors after reading. Default: none')
	print('  -e, --interleave <interleave>')
	print('      Interleave sectors before writing. Default: none')
	print('  -w, --write-format <format>')
	print('      Specify format of output files. Default: dc42')
	print('  -N, --blu-device-name <name>')
	print('      Specify device name for writing BLU images. Known values:')
	print('      "PROFILE", "PROFILE 10", "WIDGET-10", "PRIAMDTATOWER"')
	print('  -T, --blu-device-type <hex>')
	print('      Specify device type for writing BLU images. Known values:')
	print('      ProFile: 000000; Widget: 000100; Priam: 00FF00')
	print('  -o, --output <spec>')
	print('      Specify output directory, file path, or file name. Plain file names')
	print('      will be treated as relative to the parent directory of the input file;')
	print('      for the current directory, use ./ before the file name.')
	print('  -n, --dry-run')
	print('      Process arguments and read input files, but do not write any output')
	print('      files. Instead, only report which files would have been written.')
	print('')
	print('Formats:')
	print('  dc42        DiskCopy 4.2')
	print('  blu         BLU (Basic Lisa Utility) 0.90')
	print('  lisaem      ProFile images used by the LisaEm emulator; equivalent')
	print('              to `-r dc42 -s 512 -t 20 -d lisaem` when reading')
	print('              or `-w dc42 -s 512 -t 20 -e lisaem` when writing.')
	print('  esprofile   ProFile images used by the ESProFile emulator; equivalent')
	print('              to `-r tdtd -s 512 -t 20 -d none` when reading')
	print('              or `-w tdtd -s 512 -t 20 -e none` when writing.')
	print('  tdtd        Raw format: tag, data; tag, data; ...')
	print('  dtdt        Raw format: data, tag; data, tag; ...')
	print('  dtxdtx      Raw format: data, tag, padding; data, tag, padding; ...')
	print('  tdxtdx      Raw format: tag, data, padding; tag, data, padding; ...')
	print('  txdtxd      Raw format: tag, padding, data; tag, padding, data; ...')
	print('  dxtdxt      Raw format: data, padding, tag; data, padding, tag; ...')
	print('  xtdxtd      Raw format: padding, tag, data; padding, tag, data; ...')
	print('  xdtxdt      Raw format: padding, data, tag; padding, data, tag; ...')
	print('  ddtt        Raw format: data, data, ...; tag, tag, ...')
	print('  ttdd        Raw format: tag, tag, ...; data, data, ...')
	print('  ddtxtx      Raw format: data, data, ...; tag, padding, tag, padding, ...')
	print('  txtxdd      Raw format: tag, padding, tag, padding, ...; data, data, ...')
	print('  dd          Raw format, data only: data, data, ...')
	print('  tt          Raw format, tags only: tag, tag, ...')
	print('  txtx        Raw format, tags only: tag, padding, tag, padding, ...')
	print('')
	print('The padding size is always equal to the sector size minus the tag size.')
	print('')
	print('Sector Count:')
	print('  720         MFM Single-Sided (360K)')
	print('  1440        MFM Double-Sided (720K)')
	print('  2880        MFM High-Density (1440K)')
	print('  800         GCR Single-Sided (400K)')
	print('  1600        GCR Double-Sided (800K)')
	print('  3200        GCR High-Density (1600K)')
	print('  1702        Twiggy (851K)')
	print('  9728        ProFile 5M (4864K; 4.75MiB)')
	print('  19456       ProFile 10M (9728K; 9.5MiB)')
	print('  19456       Widget 10M (9728K; 9.5MiB)')
	print('  38912       Widget 20M (19456K; 19MiB)')
	print('  142460      Priam DataTower (71230K; 69.56MiB)')
	print('')
	print('Tag Size:')
	print('  0           None')
	print('  12          Twiggy, Sony')
	print('  20          ProFile, Widget')
	print('  24          Priam DataTower')
	print('')
	print('Interleave:')
	print('  none        No interleave.')
	print('  lisaem      For ProFile images used by the LisaEm emulator; equivalent')
	print('              to `-d 0,13,10,7,4,1,14,11,8,5,2,15,12,9,6,3` when reading')
	print('              or `-e 0,5,10,15,4,9,14,3,8,13,2,7,12,1,6,11` when writing.')
	print('  0,3,1,2     A custom interleave. Specify sector numbers separated by commas.')
	print('              Must be a complete mapping with no duplicate or missing numbers:')
	print('              0,3,1,2 is valid; 0,3,1,1,2 and 0,3,2 are not.')
	print('')
	print('Examples:')
	print('  Create a blank 5M ProFile image for LisaEm:')
	print('      dc42.py -c 9728 -w lisaem blank.dc42')
	print('    Equivalently:')
	print('      dc42.py -c 9728 -w dc42 -s 512 -t 20 -e lisaem blank.dc42')
	print('  Create a blank 10M ProFile image for ESProFile:')
	print('      dc42.py -c 19456 -w esprofile blank.image')
	print('    Equivalently:')
	print('      dc42.py -c 19456 -w tdtd -s 512 -t 20 -e none blank.image')
	print('  Convert a LisaEm ProFile image to an ESProFile image:')
	print('      dc42.py -x -r lisaem -w esprofile -o out.image in.dc42')
	print('    Equivalently:')
	print('      dc42.py -x -r dc42 -w tdtd -s 512 -t 20 -d lisaem -e none -o out.image...')
	print('  Convert an ESProFile image to a LisaEm ProFile image:')
	print('      dc42.py -x -r esprofile -w lisaem -o out.dc42 in.image')
	print('    Equivalently:')
	print('      dc42.py -x -r tdtd -w dc42 -s 512 -t 20 -d none -e lisaem -o out.dc42 ...')
	print('  Convert a DiskCopy 4.2 image to a raw image without tags:')
	print('      dc42.py -x -r dc42 -w dd -o out.img in.dc42')

def main():
	parseOpts = True
	modeInfo = False
	modeVerify = False
	modeConvert = False
	modeCreate = False
	createSectorCount = 800
	readFormat = 'dc42'
	rawSectorSize = 512
	rawTagSize = 0
	readInterleave = None
	writeInterleave = None
	writeFormat = 'dc42'
	bluDeviceName = None
	bluDeviceType = None
	outputDirectory = None
	outputFileName = None
	dryRun = False

	def create():
		d = DC42()
		d.clear(createSectorCount, rawSectorSize, rawTagSize)
		return d

	def read(path):
		d = DC42()
		if readFormat == 'dc42':
			d.read(path, rawSectorSize)
		elif readFormat == 'blu':
			d.readBLU(path, rawSectorSize)
		else:
			d.readRaw(path, readFormat, rawSectorSize, rawTagSize)
		if readInterleave:
			d.interleave(readInterleave)
		return d

	def outputPath(inputPath):
		inputDirectory, inputFileName = os.path.split(inputPath)
		inputBaseName, inputExtension = os.path.splitext(inputFileName)
		outputExtension = '.dc42' if writeFormat == 'dc42' else '.image'
		return os.path.join(
			outputDirectory if outputDirectory else inputDirectory,
			outputFileName if outputFileName else (inputBaseName + outputExtension))

	def write(d, path):
		if writeInterleave:
			d.interleave(writeInterleave)
		if writeFormat == 'dc42':
			if dryRun:
				print('\tWould have written DiskCopy 4.2 image to %s' % path)
			else:
				d.write(path)
				print('\tWrote DiskCopy 4.2 image to %s' % path)
		elif writeFormat == 'blu':
			if dryRun:
				print('\tWould have written BLU 0.90 image to %s' % path)
			else:
				d.writeBLU(path, bluDeviceName, bluDeviceType)
				print('\tWrote BLU 0.90 image to %s' % path)
		else:
			if dryRun:
				print('\tWould have written raw image to %s' % path)
			else:
				d.writeRaw(path, writeFormat)
				print('\tWrote raw image to %s' % path)

	def process(path):
		print(path)
		if modeCreate:
			write(create(), path)
		elif modeConvert:
			write(read(path), outputPath(path))
		elif modeInfo and modeVerify:
			read(path).print('\t', True)
		elif modeVerify:
			read(path).verify('\t')
		else:
			read(path).print('\t', False)

	args = sys.argv[1:]
	if not args:
		printOptions()
		return
	while args:
		arg = args.pop(0)
		if parseOpts and arg.startswith('-'):
			if arg == '--':
				parseOpts = False
			elif arg in ['-i', '--info']:
				modeInfo = True
				modeConvert = False
				modeCreate = False
			elif arg in ['-v', '--verify']:
				modeVerify = True
				modeConvert = False
				modeCreate = False
			elif arg in ['-x', '--convert']:
				modeInfo = False
				modeVerify = False
				modeConvert = True
				modeCreate = False
			elif arg in ['-c', '--create'] and args:
				modeInfo = False
				modeVerify = False
				modeConvert = False
				modeCreate = True
				arg = args.pop(0)
				try:
					arg = int(arg)
					if arg > 0:
						createSectorCount = arg
					else:
						print('Error: Invalid sector count: %s' % arg)
				except ValueError:
					print('Error: Invalid sector count: %s' % arg)
			elif arg in ['-r', '--read', '--read-format'] and args:
				readFormat = args.pop(0)
				if readFormat == 'lisaem':
					readFormat = 'dc42'
					rawSectorSize = 512
					rawTagSize = 20
					readInterleave = INTERLEAVE_LISAEM_TO_RAW
				elif readFormat == 'esprofile':
					readFormat = 'tdtd'
					rawSectorSize = 512
					rawTagSize = 20
					readInterleave = None
			elif arg in ['-s', '--sector-size'] and args:
				arg = args.pop(0)
				try:
					arg = int(arg)
					if arg > 0:
						rawSectorSize = arg
					else:
						print('Error: Invalid sector size: %s' % arg)
				except ValueError:
					print('Error: Invalid sector size: %s' % arg)
			elif arg in ['-t', '--tag-size'] and args:
				arg = args.pop(0)
				try:
					arg = int(arg)
					if arg >= 0:
						rawTagSize = arg
					else:
						print('Error: Invalid tag size: %s' % arg)
				except ValueError:
					print('Error: Invalid tag size: %s' % arg)
			elif arg in ['-d', '--deinterleave'] and args:
				arg = args.pop(0)
				if arg == 'none':
					readInterleave = None
				elif arg == 'lisaem':
					readInterleave = INTERLEAVE_LISAEM_TO_RAW
				else:
					try:
						arg = [int(a.strip()) for a in arg.split(',')]
						if sorted(arg) == list(range(len(arg))):
							readInterleave = arg
						else:
							arg = ','.join(str(a) for a in arg)
							print('Error: Incomplete interleave: %s' % arg)
					except ValueError:
						print('Error: Invalid interleave: %s' % arg)
			elif arg in ['-e', '--interleave'] and args:
				arg = args.pop(0)
				if arg == 'none':
					writeInterleave = None
				elif arg == 'lisaem':
					writeInterleave = INTERLEAVE_RAW_TO_LISAEM
				else:
					try:
						arg = [int(a.strip()) for a in arg.split(',')]
						if sorted(arg) == list(range(len(arg))):
							writeInterleave = arg
						else:
							arg = ','.join(str(a) for a in arg)
							print('Error: Incomplete interleave: %s' % arg)
					except ValueError:
						print('Error: Invalid interleave: %s' % arg)
			elif arg in ['-w', '--write', '--write-format'] and args:
				writeFormat = args.pop(0)
				if writeFormat == 'lisaem':
					writeFormat = 'dc42'
					rawSectorSize = 512
					rawTagSize = 20
					writeInterleave = INTERLEAVE_RAW_TO_LISAEM
				elif writeFormat == 'esprofile':
					writeFormat = 'tdtd'
					rawSectorSize = 512
					rawTagSize = 20
					writeInterleave = None
			elif arg in ['-N', '--blu-device-name'] and args:
				arg = args.pop(0)
				bluDeviceName = arg if arg and arg != 'none' else None
			elif arg in ['-T', '--blu-device-type'] and args:
				arg = args.pop(0)
				if arg and arg != 'none':
					try:
						arg = int(arg, 16)
						if arg >= 0 and arg <= 0xFFFFFF:
							bluDeviceType = arg
						else:
							print('Error: Invalid device type: %s' % arg)
					except ValueError:
						print('Error: Invalid device type: %s' % arg)
				else:
					bluDeviceType = None
			elif arg in ['-o', '--output'] and args:
				arg = args.pop(0)
				if os.path.isdir(arg):
					outputDirectory = arg
					outputFileName = None
				else:
					dname, fname = os.path.split(arg)
					outputDirectory = dname if dname else None
					outputFileName = fname if fname else None
			elif arg in ['-n', '--dry-run']:
				dryRun = True
			elif arg in ['-h', '--help']:
				printOptions()
			else:
				print('Error: Unknown option: %s' % arg)
		else:
			try:
				process(arg)
			except Exception as e:
				print('\tError: %s' % e)
			outputFileName = None

if __name__ == '__main__':
	main()
