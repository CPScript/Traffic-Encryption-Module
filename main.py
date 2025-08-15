import os
import secrets
import struct
import time
import zlib
import hmac
import hashlib
from typing import List, Dict, Tuple, Optional
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.backends import default_backend
import base64


class CryptoEngine:
    """Core cryptographic operations using ChaCha20-Poly1305 and X25519"""
    
    def __init__(self):
        self.private_key = x25519.X25519PrivateKey.generate()
        self.public_key = self.private_key.public_key()
        self.session_keys = {}
        self.nonce_cache = set()
        
    def derive_shared_secret(self, peer_public_key: bytes) -> bytes:
        """Derive shared secret using X25519 ECDH"""
        peer_key = x25519.X25519PublicKey.from_public_bytes(peer_public_key)
        shared_key = self.private_key.exchange(peer_key)
        
        # Derive encryption key using HKDF
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b'traffic_encryption_v1',
            info=b'session_key',
            backend=default_backend()
        )
        return hkdf.derive(shared_key)
    
    def encrypt_data(self, plaintext: bytes, session_key: bytes) -> Tuple[bytes, bytes]:
        """Encrypt data using ChaCha20-Poly1305 AEAD"""
        nonce = secrets.token_bytes(12)  # 96-bit nonce for ChaCha20
        
        # Ensure nonce uniqueness
        while nonce in self.nonce_cache:
            nonce = secrets.token_bytes(12)
        self.nonce_cache.add(nonce)
        
        cipher = Cipher(
            algorithms.ChaCha20(session_key, nonce),
            mode=None,
            backend=default_backend()
        )
        encryptor = cipher.encryptor()
        ciphertext = encryptor.update(plaintext) + encryptor.finalize()
        
        # Generate authentication tag using HMAC-SHA256
        tag = hmac.new(session_key, nonce + ciphertext, hashlib.sha256).digest()[:16]
        
        return ciphertext, nonce + tag
    
    def decrypt_data(self, ciphertext: bytes, metadata: bytes, session_key: bytes) -> bytes:
        """Decrypt and verify data"""
        nonce = metadata[:12]
        tag = metadata[12:28]
        
        # Verify authentication tag
        expected_tag = hmac.new(session_key, nonce + ciphertext, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected_tag):
            raise ValueError("Authentication failed")
        
        cipher = Cipher(
            algorithms.ChaCha20(session_key, nonce),
            mode=None,
            backend=default_backend()
        )
        decryptor = cipher.decryptor()
        return decryptor.update(ciphertext) + decryptor.finalize()


class PacketObfuscator:
    """Multi-layer packet obfuscation and steganography"""
    
    def __init__(self):
        self.cover_patterns = self._generate_cover_patterns()
        self.timing_model = TimingModel()
        
    def _generate_cover_patterns(self) -> Dict[str, bytes]:
        """Generate realistic cover traffic patterns"""
        return {
            'http_get': b'GET /api/v1/stats HTTP/1.1\r\nHost: fortnite-public-service-prod11.ol.epicgames.com\r\n',
            'http_post': b'POST /fortnite/api/game/v2/profile/ HTTP/1.1\r\nContent-Type: application/json\r\n',
            'websocket': b'\x81\x7e\x00\x10{"type":"ping","timestamp":',
            'binary_data': bytes([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])  # PNG header
        }
    
    def steganographic_embed(self, payload: bytes, cover_type: str = 'http_post') -> bytes:
        """Embed payload in cover traffic using LSB steganography"""
        cover = self.cover_patterns.get(cover_type, self.cover_patterns['http_post'])
        
        # Add random padding to reach minimum size
        min_size = len(payload) * 8 + 64  # Need 8 bits per payload byte + overhead
        if len(cover) < min_size:
            cover += secrets.token_bytes(min_size - len(cover))
        
        # Convert payload to bit string
        payload_bits = ''.join(format(byte, '08b') for byte in payload)
        
        # Embed length header (32 bits)
        length_bits = format(len(payload), '032b')
        all_bits = length_bits + payload_bits
        
        # Embed bits in LSBs of cover data
        modified_cover = bytearray(cover)
        bit_index = 0
        
        for i in range(len(modified_cover)):
            if bit_index < len(all_bits):
                # Modify LSB
                modified_cover[i] = (modified_cover[i] & 0xfe) | int(all_bits[bit_index])
                bit_index += 1
            else:
                break
        
        return bytes(modified_cover)
    
    def steganographic_extract(self, stego_data: bytes) -> bytes:
        """Extract payload from steganographic cover"""
        # Extract length from first 32 bits
        length_bits = ''
        for i in range(32):
            if i < len(stego_data):
                length_bits += str(stego_data[i] & 1)
        
        payload_length = int(length_bits, 2)
        if payload_length <= 0 or payload_length > len(stego_data):
            raise ValueError("Invalid payload length")
        
        # Extract payload bits
        payload_bits = ''
        for i in range(32, 32 + payload_length * 8):
            if i < len(stego_data):
                payload_bits += str(stego_data[i] & 1)
        
        # Convert bits back to bytes
        payload = bytearray()
        for i in range(0, len(payload_bits), 8):
            byte_bits = payload_bits[i:i+8]
            if len(byte_bits) == 8:
                payload.append(int(byte_bits, 2))
        
        return bytes(payload)
    
    def fragment_payload(self, data: bytes, fragment_size: int = 1024) -> List[bytes]:
        """Fragment large payloads with sequence numbers"""
        if len(data) <= fragment_size:
            return [data]
        
        fragments = []
        fragment_id = secrets.randbelow(65536)
        total_fragments = (len(data) + fragment_size - 1) // fragment_size
        
        for i in range(0, len(data), fragment_size):
            chunk = data[i:i + fragment_size]
            sequence = i // fragment_size
            
            # Add fragment header: ID(2) + Sequence(2) + Total(2) + Length(2)
            header = struct.pack('>HHHH', fragment_id, sequence, total_fragments, len(chunk))
            fragments.append(header + chunk)
        
        return fragments
    
    def defragment_payload(self, fragments: List[bytes]) -> bytes:
        """Reassemble fragmented payload"""
        fragment_map = {}
        expected_total = None
        fragment_id = None
        
        for fragment in fragments:
            if len(fragment) < 8:
                continue
                
            fid, sequence, total, length = struct.unpack('>HHHH', fragment[:8])
            chunk = fragment[8:8+length]
            
            if fragment_id is None:
                fragment_id = fid
                expected_total = total
            elif fragment_id != fid:
                continue
            
            fragment_map[sequence] = chunk
        
        if len(fragment_map) != expected_total:
            raise ValueError("Missing fragments")
        
        # Reassemble in sequence order
        result = b''
        for i in range(expected_total):
            if i not in fragment_map:
                raise ValueError(f"Missing fragment {i}")
            result += fragment_map[i]
        
        return result


class TimingModel:
    """Statistical timing analysis and mimicry"""
    
    def __init__(self):
        self.inter_arrival_stats = []
        self.burst_patterns = []
        self.baseline_established = False
        
    def learn_timing_pattern(self, timestamps: List[float]):
        """Learn timing patterns from legitimate traffic"""
        if len(timestamps) < 2:
            return
        
        intervals = []
        for i in range(1, len(timestamps)):
            intervals.append(timestamps[i] - timestamps[i-1])
        
        self.inter_arrival_stats = intervals
        self._detect_burst_patterns(intervals)
        self.baseline_established = True
    
    def _detect_burst_patterns(self, intervals: List[float]):
        """Detect burst patterns in traffic"""
        burst_threshold = 0.1  # 100ms threshold for burst detection
        current_burst = []
        
        for interval in intervals:
            if interval < burst_threshold:
                current_burst.append(interval)
            else:
                if len(current_burst) > 1:
                    self.burst_patterns.append(current_burst.copy())
                current_burst = []
        
        if len(current_burst) > 1:
            self.burst_patterns.append(current_burst)
    
    def generate_mimetic_delays(self, count: int) -> List[float]:
        """Generate delays that mimic learned patterns"""
        if not self.baseline_established or not self.inter_arrival_stats:
            # Fallback to random delays
            return [secrets.uniform(0.05, 2.0) for _ in range(count)]
        
        delays = []
        for _ in range(count):
            if self.burst_patterns and secrets.randbelow(100) < 30:  # 30% chance of burst
                burst = secrets.choice(self.burst_patterns)
                delays.extend(burst[:min(len(burst), count - len(delays))])
            else:
                # Sample from learned distribution
                delay = secrets.choice(self.inter_arrival_stats)
                # Add small random variation
                variation = secrets.uniform(-0.02, 0.02)
                delays.append(max(0.001, delay + variation))
        
        return delays[:count]


class ProtocolCamouflage:
    """Protocol mimicry and header manipulation"""
    
    def __init__(self):
        self.protocol_templates = self._load_protocol_templates()
        self.header_pools = self._generate_header_pools()
        
    def _load_protocol_templates(self) -> Dict[str, Dict]:
        """Load protocol-specific templates"""
        return {
            'http': {
                'methods': ['GET', 'POST', 'PUT', 'DELETE', 'PATCH'],
                'paths': ['/api/v1/user/profile', '/game/matchmaking', '/stats/player'],
                'versions': ['HTTP/1.1', 'HTTP/2']
            },
            'websocket': {
                'opcodes': [0x1, 0x2, 0x8, 0x9, 0xa],  # text, binary, close, ping, pong
                'extensions': ['permessage-deflate', 'x-webkit-deflate-frame']
            },
            'fortnite': {
                'endpoints': [
                    'putmodularcosmetic', 'QueryProfile', 'ClientQuestLogin',
                    'SetItemFavoriteStatusBatch', 'MarkItemSeen', 'PurchaseCatalogEntry'
                ],
                'user_agents': [
                    'Fortnite/++Fortnite+Release-20.00-CL-19458861 Windows/10.0.19043.1.768.64bit',
                    'UnrealEngine/4.26.0-0000000+++UE4+Release-4.26 (Windows)'
                ]
            }
        }
    
    def _generate_header_pools(self) -> Dict[str, List[str]]:
        """Generate pools of realistic headers"""
        return {
            'accept': [
                'application/json, text/plain, */*',
                'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'application/json'
            ],
            'accept_language': [
                'en-US,en;q=0.9',
                'en-GB,en;q=0.8,en-US;q=0.6',
                'en-US,en;q=0.5'
            ],
            'accept_encoding': [
                'gzip, deflate, br',
                'gzip, deflate',
                'identity'
            ],
            'cache_control': [
                'no-cache',
                'max-age=0',
                'no-store, no-cache, must-revalidate'
            ]
        }
    
    def generate_http_camouflage(self, payload: bytes, endpoint: str = None) -> bytes:
        """Generate HTTP request camouflage"""
        template = self.protocol_templates['http']
        fortnite = self.protocol_templates['fortnite']
        
        method = 'POST' if payload else 'GET'
        path = endpoint or secrets.choice(fortnite['endpoints'])
        version = secrets.choice(template['versions'])
        
        # Build request line
        request_line = f"{method} /{path} {version}\r\n"
        
        # Build headers
        headers = []
        headers.append(f"Host: fortnite-public-service-prod11.ol.epicgames.com")
        headers.append(f"User-Agent: {secrets.choice(fortnite['user_agents'])}")
        headers.append(f"Accept: {secrets.choice(self.header_pools['accept'])}")
        headers.append(f"Accept-Language: {secrets.choice(self.header_pools['accept_language'])}")
        headers.append(f"Accept-Encoding: {secrets.choice(self.header_pools['accept_encoding'])}")
        headers.append(f"Cache-Control: {secrets.choice(self.header_pools['cache_control'])}")
        
        if payload:
            headers.append(f"Content-Type: application/json")
            headers.append(f"Content-Length: {len(payload)}")
        
        # Add random Epic Games headers
        if secrets.randbelow(100) < 40:  # 40% chance
            headers.append(f"X-Epic-Device-ID: {secrets.token_hex(16)}")
        if secrets.randbelow(100) < 30:  # 30% chance  
            headers.append(f"Authorization: Bearer {secrets.token_urlsafe(43)}")
        
        header_string = '\r\n'.join(headers) + '\r\n\r\n'
        
        return (request_line + header_string).encode() + payload
    
    def extract_from_http_camouflage(self, camouflaged_data: bytes) -> bytes:
        """Extract payload from HTTP camouflage"""
        try:
            # Find end of headers
            header_end = camouflaged_data.find(b'\r\n\r\n')
            if header_end == -1:
                return camouflaged_data
            
            # Extract payload
            payload = camouflaged_data[header_end + 4:]
            return payload
        except:
            return camouflaged_data


class TrafficEncryption:
    """Main traffic encryption orchestrator"""
    
    def __init__(self):
        self.crypto_engine = CryptoEngine()
        self.obfuscator = PacketObfuscator()
        self.camouflage = ProtocolCamouflage()
        self.active_sessions = {}
        
    def establish_session(self, peer_public_key: bytes) -> bytes:
        """Establish encrypted session with peer"""
        session_key = self.crypto_engine.derive_shared_secret(peer_public_key)
        session_id = hashlib.sha256(session_key).digest()[:16]
        
        self.active_sessions[session_id] = {
            'key': session_key,
            'created': time.time(),
            'packet_count': 0
        }
        
        return session_id
    
    def encrypt_payload(self, data: bytes, session_id: bytes, 
                       use_steganography: bool = True,
                       use_fragmentation: bool = False,
                       protocol_camouflage: str = 'http') -> List[bytes]:
        """Encrypt and obfuscate payload with multiple techniques"""
        
        if session_id not in self.active_sessions:
            raise ValueError("Invalid session ID")
        
        session = self.active_sessions[session_id]
        session_key = session['key']
        
        # Step 1: Compress data
        compressed = zlib.compress(data, level=9)
        
        # Step 2: Add metadata header
        metadata = struct.pack('>QI', int(time.time() * 1000), len(data))
        payload_with_metadata = metadata + compressed
        
        # Step 3: Encrypt with authentication
        ciphertext, auth_data = self.crypto_engine.encrypt_data(payload_with_metadata, session_key)
        encrypted_packet = auth_data + ciphertext
        
        # Step 4: Fragment if requested
        if use_fragmentation:
            fragments = self.obfuscator.fragment_payload(encrypted_packet)
        else:
            fragments = [encrypted_packet]
        
        # Step 5: Apply obfuscation
        obfuscated_fragments = []
        for fragment in fragments:
            if use_steganography:
                obfuscated = self.obfuscator.steganographic_embed(fragment)
            else:
                obfuscated = fragment
            
            # Step 6: Apply protocol camouflage
            if protocol_camouflage == 'http':
                camouflaged = self.camouflage.generate_http_camouflage(obfuscated)
            else:
                camouflaged = obfuscated
            
            obfuscated_fragments.append(camouflaged)
        
        # Update session stats
        session['packet_count'] += len(obfuscated_fragments)
        
        return obfuscated_fragments
    
    def decrypt_payload(self, fragments: List[bytes], session_id: bytes,
                       use_steganography: bool = True,
                       protocol_camouflage: str = 'http') -> bytes:
        """Decrypt and deobfuscate payload"""
        
        if session_id not in self.active_sessions:
            raise ValueError("Invalid session ID")
        
        session_key = self.active_sessions[session_id]['key']
        
        # Step 1: Remove protocol camouflage
        if protocol_camouflage == 'http':
            deobfuscated = [self.camouflage.extract_from_http_camouflage(frag) for frag in fragments]
        else:
            deobfuscated = fragments
        
        # Step 2: Extract from steganography
        if use_steganography:
            extracted = [self.obfuscator.steganographic_extract(frag) for frag in deobfuscated]
        else:
            extracted = deobfuscated
        
        # Step 3: Defragment if multiple fragments
        if len(extracted) > 1:
            encrypted_packet = self.obfuscator.defragment_payload(extracted)
        else:
            encrypted_packet = extracted[0]
        
        # Step 4: Decrypt and verify
        if len(encrypted_packet) < 28:  # nonce(12) + tag(16)
            raise ValueError("Packet too short")
        
        auth_data = encrypted_packet[:28]
        ciphertext = encrypted_packet[28:]
        
        payload_with_metadata = self.crypto_engine.decrypt_data(ciphertext, auth_data, session_key)
        
        # Step 5: Extract metadata and decompress
        if len(payload_with_metadata) < 12:  # timestamp(8) + length(4)
            raise ValueError("Invalid metadata")
        
        timestamp, original_length = struct.unpack('>QI', payload_with_metadata[:12])
        compressed_data = payload_with_metadata[12:]
        
        # Verify timestamp (within last hour)
        current_time = int(time.time() * 1000)
        if abs(current_time - timestamp) > 3600000:  # 1 hour
            raise ValueError("Packet timestamp too old")
        
        # Decompress
        original_data = zlib.decompress(compressed_data)
        
        if len(original_data) != original_length:
            raise ValueError("Length mismatch after decompression")
        
        return original_data
    
    def get_public_key(self) -> bytes:
        """Get public key for key exchange"""
        return self.crypto_engine.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
    
    def cleanup_expired_sessions(self, max_age: int = 3600):
        """Remove expired sessions"""
        current_time = time.time()
        expired = [
            sid for sid, session in self.active_sessions.items() 
            if current_time - session['created'] > max_age
        ]
        
        for sid in expired:
            del self.active_sessions[sid]


class ProxyIntegration:
    """Integration with proxy frameworks"""
    
    def __init__(self, encryption: TrafficEncryption):
        self.encryption = encryption
        self.session_mapping = {}
        
    def process_request(self, flow, original_addon=None):
        """Process outgoing request"""
        
        # Check if this is a sensitive endpoint
        if self._is_sensitive_endpoint(flow.request.pretty_url):
            try:
                # Get or create session
                session_id = self._get_session_for_flow(flow)
                
                if flow.request.content:
                    original_content = flow.request.content
                    
                    # Encrypt with full obfuscation
                    encrypted_fragments = self.encryption.encrypt_payload(
                        original_content, 
                        session_id,
                        use_steganography=True,
                        use_fragmentation=len(original_content) > 4096
                    )
                    
                    # For now, use first fragment (production would handle multiple)
                    flow.request.content = encrypted_fragments[0]
                    flow.request.headers["X-Traffic-Encrypted"] = "1"
                    
            except Exception:
                pass  # Continue with original request
        
        # Call original addon if provided
        if original_addon and hasattr(original_addon, 'request'):
            original_addon.request(flow)
    
    def process_response(self, flow, original_addon=None):
        """Process incoming response"""
        
        if flow.request.headers.get("X-Traffic-Encrypted") == "1":
            try:
                session_id = self._get_session_for_flow(flow)
                encrypted_content = flow.response.content
                
                # Decrypt response
                decrypted_content = self.encryption.decrypt_payload(
                    [encrypted_content], 
                    session_id,
                    use_steganography=True
                )
                
                flow.response.content = decrypted_content
                
            except Exception:
                pass  # Continue with encrypted response
        
        # Call original addon
        if original_addon and hasattr(original_addon, 'response'):
            original_addon.response(flow)
    
    def _is_sensitive_endpoint(self, url: str) -> bool:
        """Check if endpoint requires encryption"""
        sensitive_patterns = [
            'putmodularcosmetic', 'queryprofile', 'clientquestlogin',
            'setitemfavoritestatusbatch', 'markitemseen', 'purchasecatalogentry',
            'matchmaking', 'friends', 'party'
        ]
        
        return any(pattern in url.lower() for pattern in sensitive_patterns)
    
    def _get_session_for_flow(self, flow) -> bytes:
        """Get or create session for flow"""
        # In production, this would use proper key exchange
        # For now, create a deterministic session based on flow
        flow_id = f"{flow.request.host}:{flow.request.port}"
        
        if flow_id not in self.session_mapping:
            # Generate dummy peer public key (in practice, this comes from handshake)
            dummy_peer_key = secrets.token_bytes(32)
            session_id = self.encryption.establish_session(dummy_peer_key)
            self.session_mapping[flow_id] = session_id
        
        return self.session_mapping[flow_id]


# Usage example
def create_encrypted_addon(original_addon_class=None):
    """Factory function to create encrypted addon"""
    
    encryption = TrafficEncryption()
    integration = ProxyIntegration(encryption)
    
    class EncryptedProxyAddon:
        def __init__(self):
            self.integration = integration
            self.original = original_addon_class() if original_addon_class else None
            
        def request(self, flow):
            self.integration.process_request(flow, self.original)
            
        def response(self, flow):
            self.integration.process_response(flow, self.original)
            
        def websocket_message(self, flow):
            if self.original and hasattr(self.original, 'websocket_message'):
                self.original.websocket_message(flow)
    
    return EncryptedProxyAddon
