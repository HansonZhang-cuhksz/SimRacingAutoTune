"""The reference driver: the program that drives the car for a measurement.

The point of a reference driver is that it is the same every time. A
human's pace moves as they learn, and that movement is what makes two
sessions hard to compare. The driver here follows the racing line the tool
already reads, and it is fed by the Custom Shaders Patch's custom-AI
interface (`ADR-0006`).
"""
