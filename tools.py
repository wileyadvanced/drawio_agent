import zlib
import base64
import urllib.parse

def encode_diagram_data(xml_content: str) -> str:
    """
    Compresses and encodes the XML content for use in a draw.io URL hash.
    Format: #R<deflated_base64_url_encoded>
    """
    # 1. URL Encode the XML first (standard practice for draw.io raw data)
    # Actually, draw.io expects raw deflation of the string.
    
    # Standard algorithm for draw.io parameter:
    # 1. Deflate (raw, no header)
    # 2. Base64 encode
    
    # zlib.compress includes header/checksum. 
    # To get raw deflate: wbits=-15
    compressed_data = zlib.compress(xml_content.encode('utf-8'), wbits=-15)
    
    # Base64 encode
    encoded_data = base64.b64encode(compressed_data).decode('utf-8')
    
    return encoded_data

def create_drawio_url(xml_content: str, title: str = "Diagram") -> str:
    """
    Creates a full viewer/editor URL.
    """
    encoded = encode_diagram_data(xml_content)
    # R = Raw/Compressed data param
    return f"https://viewer.diagrams.net/?lightbox=1&highlight=0000ff&edit=_blank&layers=1&nav=1&title={urllib.parse.quote(title)}#R{encoded}"
