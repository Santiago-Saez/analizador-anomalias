"""Analizador de logs para ficheros grandes (streaming, memoria acotada)."""
from .parsers import detect_format, parse_line, ParsedLog
from .drain import Drain, LogCluster
from .timeline import Timeline, detect_anomalies
from .analyzer import analyze_file

__all__ = ["detect_format", "parse_line", "ParsedLog", "Drain", "LogCluster", "Timeline", "detect_anomalies", "analyze_file"]
