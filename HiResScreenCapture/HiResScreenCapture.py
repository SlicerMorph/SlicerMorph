import os

import qt, ctk
import slicer
import vtk

import ScreenCapture
from slicer.ScriptedLoadableModule import *

from HiResScreenCaptureLib.SlicerMorphViewerSize import ViewerSizeController


def isActorVisible(camera, actor):
    # Create a list to store the frustum planes
    frustumPlanes = [0.0] * 24

    # Get the frustum planes from the camera
    camera.GetFrustumPlanes(1.0, frustumPlanes)

    # Create a vtkPlanes object using the frustum planes
    planes = vtk.vtkPlanes()
    planes.SetFrustumPlanes(frustumPlanes)

    # Get the bounds of the actor
    bounds = actor.GetBounds()

    # Check if the bounding box is within the view frustum
    for i in range(0, 6):
        plane = vtk.vtkPlane()
        planes.GetPlane(i, plane)
        if plane.EvaluateFunction(bounds[:3]) * plane.EvaluateFunction(bounds[3:]) > 0:
            # If the product is positive, then one of the box's corners is outside this plane
            return False
    return True


#
# HiResScreenCapture
#

class HiResScreenCapture(ScriptedLoadableModule):
    """Uses ScriptedLoadableModule base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "HiRes Screen Capture"  # TODO: make this more human readable by adding spaces
        self.parent.categories = ["SlicerMorph.Utilities"]
        self.parent.dependencies = []  # TODO: add here list of module names that this module requires
        self.parent.contributors = ["Oshane Thomas (SCRI), Murat Maga (UW)"]  # TODO: replace with "Firstname Lastname
        # (Organization)"
        # TODO: update with short description of the module and a link to online module documentation
        self.parent.helpText = """
The "High Resolution Screen Capture" module allows users to capture and save high-quality screenshots from the Slicer application. Decorate the 3D viewer in exactly how you would like the screenshot. Then, specify the filename, output folder, and a scaling factor to give the desired output resolution.
"""
        # TODO: replace with organization, grant and thanks
        self.parent.acknowledgementText = """The development of the module was supported by NSF/OAC grant, "HDR Institute: Imageomics: A New Frontier of Biological Information Powered by Knowledge-Guided Machine Learnings" (Award #2118240)."""


#
# HiResScreenCaptureWidget
#

class HiResScreenCaptureWidget(ScriptedLoadableModuleWidget):
    """Uses ScriptedLoadableModuleWidget base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self, parent=None) -> None:
        """
        Called when the user opens the module the first time and the widget is initialized.
        """
        ScriptedLoadableModuleWidget.__init__(self, parent)
        self.finalresolutionDisplayLabel = None
        self.updateTimer = None
        self.currentScaleFactor = 1.0  # Default scale factor
        self.selectOutputFileButton = None
        self.applyButton = None
        self.resolutionSpinBox = None  # Use a QDoubleSpinBox for resolution factor
        self.outputFileLineEdit = None
        self.removeBackgroundCheckBox = None
        self.logic = None
        self.viewerSizeController = None

    def setup(self) -> None:
        """
        Called when the user opens the module the first time and the widget is initialized.
        """
        ScriptedLoadableModuleWidget.setup(self)

        # Ensure layout alignment is set to top
        self.layout.setAlignment(qt.Qt.AlignTop)

        parametersCollapsibleButton = ctk.ctkCollapsibleButton()
        parametersCollapsibleButton.text = "Screen Capture Settings"
        self.layout.addWidget(parametersCollapsibleButton)

        parametersFormLayout = qt.QFormLayout(parametersCollapsibleButton)

        # 3D Viewer Size Section (provided by the shared controller)
        viewerSizeLabel = qt.QLabel("<b>3D Viewer Size Settings</b>")
        parametersFormLayout.addRow(viewerSizeLabel)

        self.viewerSizeController = ViewerSizeController()
        parametersFormLayout.addRow(self.viewerSizeController)
        self.viewerSizeController.sizeChanged.connect(self._onTrackedSizeChanged)

        # Separator
        separatorLabel = qt.QLabel("")
        parametersFormLayout.addRow(separatorLabel)

        # Screenshot Output Section
        screenshotLabel = qt.QLabel("<b>Screenshot Settings</b>")
        parametersFormLayout.addRow(screenshotLabel)

        # Resolution Scaling Factor (using QDoubleSpinBox)
        self.resolutionSpinBox = qt.QDoubleSpinBox()
        self.resolutionSpinBox.setRange(0.1, 100.0)  # Set appropriate range
        self.resolutionSpinBox.setSingleStep(0.1)
        self.resolutionSpinBox.setDecimals(2)
        self.resolutionSpinBox.setValue(self.currentScaleFactor)
        self.resolutionSpinBox.setMaximumWidth(100)
        self.resolutionSpinBox.valueChanged.connect(self.onResolutionFactorChanged)
        parametersFormLayout.addRow("Scaling Factor:", self.resolutionSpinBox)

        self.finalresolutionDisplayLabel = qt.QLabel("Current Resolution: Unknown")
        parametersFormLayout.addRow("Output Size:", self.finalresolutionDisplayLabel)

        # Output file QLineEdit
        self.outputFileLineEdit = qt.QLineEdit()
        self.outputFileLineEdit.setPlaceholderText("e.g., /path/to/screenshot.png")
        self.outputFileLineEdit.setMinimumWidth(200)
        self.initialDir = slicer.mrmlScene.GetRootDirectory()
        self.selectOutputFileButton = qt.QPushButton("Select Output File")
        self.selectOutputFileButton.clicked.connect(self.selectOutputFile)
        fileHBox = qt.QHBoxLayout()
        fileHBox.addWidget(self.outputFileLineEdit)
        fileHBox.addWidget(self.selectOutputFileButton)
        parametersFormLayout.addRow("Output File:", fileHBox)

        # Remove background checkbox (only applicable for PNG output)
        self.removeBackgroundCheckBox = qt.QCheckBox("Remove background")
        self.removeBackgroundCheckBox.toolTip = ("If checked, the background will be transparent in the captured image. "
                                                 "Only available for PNG format.")
        self.removeBackgroundCheckBox.checked = False
        self.removeBackgroundCheckBox.enabled = False
        parametersFormLayout.addRow("", self.removeBackgroundCheckBox)

        # Initialize the timer for updating the resolution display
        self.updateTimer = qt.QTimer()
        self.updateTimer.timeout.connect(self.updateResolutionDisplay)
        self.updateTimer.start(100)  # update every second

        # Apply button
        self.applyButton = qt.QPushButton("Export Screenshot")
        self.applyButton.clicked.connect(self.applyButtonClicked)
        self.layout.addWidget(self.applyButton)

        # Create logic class
        self.logic = HiResScreenCaptureLogic()
        self.logic.setCurrentScalFactor(self.currentScaleFactor)  # set default scale factor

        # Connect signals
        self.outputFileLineEdit.textChanged.connect(self.updateApplyButtonState)

        # Set initial state for the apply button
        self.updateApplyButtonState()

    def _onTrackedSizeChanged(self, width, height):
        """Update the output-resolution label when the controller reports a new size."""
        if width and height:
            self.finalresolutionDisplayLabel.setText(
                f"{int(round(width * self.currentScaleFactor))} x "
                f"{int(round(height * self.currentScaleFactor))}"
            )

    def updateResolutionDisplay(self):
        """Refresh the output-resolution label using the controller's current size."""
        try:
            width, height = self.viewerSizeController.currentSize()
            if width and height:
                self.finalresolutionDisplayLabel.setText(
                    f"{int(round(width * self.currentScaleFactor))} x "
                    f"{int(round(height * self.currentScaleFactor))}"
                )
        except Exception:
            pass

    def cleanup(self):
        """
        Called when the application closes and the module widget is destroyed.
        """
        if self.updateTimer:
            self.updateTimer.stop()
        if self.viewerSizeController:
            self.viewerSizeController.cleanup()

        # Properly call super with the current class name and `self`
        super().cleanup()

    def selectOutputFile(self) -> None:
        """
        Open a file selection dialog and set the output file path.
        """
        selectedFile = qt.QFileDialog.getSaveFileName(None, "Select Output File", self.initialDir, "PNG Files (*.png);;BMP Files (*.bmp);;JPG Files (*.jpg *.jpeg);;TIFF Files (*.tiff);;All Files (*)")
        if selectedFile:
            self.outputFileLineEdit.setText(selectedFile)
            self.initialDir = os.path.dirname(selectedFile)

    def onResolutionFactorChanged(self, value):
        """
        Updates the current resolution scaling factor based on user input from the spin box.
        """
        self.logic.setCurrentScalFactor(value)
        self.currentScaleFactor = value
        # Refresh the displayed output resolution.
        self.updateResolutionDisplay()

    def updateApplyButtonState(self):
        """
        Updates the state of the apply button based on the input fields and resolution factor.
        """
        if self.outputFileLineEdit.text:
          extensionList = ['.png', '.bmp', '.jpg', '.jpeg', '.tiff']
          root, ext = os.path.splitext(self.outputFileLineEdit.text)
          ext = ext.lower()
          directoryValid = os.path.isdir(os.path.dirname(self.outputFileLineEdit.text))
          if not directoryValid:
            print("Please choose a valid directory")
          extensionValid = ext in extensionList
          if not extensionValid:
            print("Please choose a valid extension (png, bmp, jpg, tiff)")
          self.applyButton.setEnabled(extensionValid and directoryValid)
          # Remove background only works with PNG (alpha channel support)
          self.removeBackgroundCheckBox.setEnabled(ext == '.png')
          if ext != '.png':
            self.removeBackgroundCheckBox.setChecked(False)
        else:
          self.applyButton.setEnabled(False)
          self.removeBackgroundCheckBox.setEnabled(False)

    def applyButtonClicked(self):
        """
        Handles the apply button click to execute screenshot logic with the current scale factor.
        """
        outputPath = self.outputFileLineEdit.text
        # Remember the directory for next time
        self.initialDir = os.path.dirname(outputPath)
        self.logic.setOutputPath(outputPath)
        self.logic.setResolutionFactor(self.currentScaleFactor)
        self.logic.setRemoveBackground(self.removeBackgroundCheckBox.checked)
        # Push the controller's pinned/undocked state into the logic.
        self.logic.viewerIsUndocked = self.viewerSizeController.isUndocked()
        self.logic.threeDWidget = self.viewerSizeController.threeDWidget()
        # Capture the 3D view chosen in the viewer combo box, also when it
        # is not undocked (threeDWidget(0) can be any view, #452).
        selectedWidget = self.viewerSizeController.selectedThreeDWidget()
        selectedViewNode = selectedWidget.mrmlViewNode() if selectedWidget else None
        self.logic.captureViewNodeID = selectedViewNode.GetID() if selectedViewNode else None
        locked = self.viewerSizeController.lockedSize()
        if locked:
            self.logic.pinnedViewerWidth, self.logic.pinnedViewerHeight = locked
        else:
            self.logic.pinnedViewerWidth = None
            self.logic.pinnedViewerHeight = None
        self.logic.runScreenCapture()


#
# HiResScreenCaptureLogic
#

class HiResScreenCaptureLogic(ScriptedLoadableModuleLogic):
    """This class should implement all the actual
    computation done by your module.  The interface
    should be such that other python code can import
    this class and make use of the functionality without
    requiring an instance of the Widget.
    Uses ScriptedLoadableModuleLogic base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self) -> None:
        """
        Called when the logic class is instantiated. Can be used for initializing member variables.
        """
        ScriptedLoadableModuleLogic.__init__(self)
        self.currentScaleFactor = None
        self.resolutionFactor = None
        self.outputPath = None
        self.customViewerWidth = None
        self.customViewerHeight = None
        self.pinnedViewerWidth = None
        self.pinnedViewerHeight = None
        self.viewerIsUndocked = False
        self.originalLayout = None
        self.threeDWidget = None
        # View node of the 3D view to capture when no viewer is undocked.
        # None falls back to the first 3D view.
        self.captureViewNodeID = None
        self.removeBackground = False

    def setResolutionFactor(self, resolutionFactor: int) -> None:
        self.resolutionFactor = resolutionFactor

    def setCurrentScalFactor(self, scaleFactor: float) -> None:
        self.currentScaleFactor = scaleFactor

    def setOutputPath(self, outputPath: str) -> None:
        self.outputPath = outputPath

    def setRemoveBackground(self, removeBackground: bool) -> None:
        self.removeBackground = removeBackground

    def undockViewer(self, viewerIndex=0) -> None:
        """
        Undock the 3D viewer for user adjustment.
        """
        if self.viewerIsUndocked:
            return

        layoutManager = slicer.app.layoutManager()
        self.originalLayout = layoutManager.layout
        self.threeDWidget = layoutManager.threeDWidget(viewerIndex)

        # Undock the widget
        self.threeDWidget.setParent(None)
        self.threeDWidget.show()
        # On macOS the VTK OpenGL surface does not repaint automatically after
        # reparenting — process pending events first so the window is fully
        # created, then force a render so the view is not blank.
        slicer.app.processEvents()
        self.threeDWidget.threeDView().renderWindow().Render()
        self.viewerIsUndocked = True

        print("3D Viewer undocked")

    def redockViewer(self) -> None:
        """
        Dock the 3D viewer back to its original layout.
        """
        if not self.viewerIsUndocked:
            return

        if self.threeDWidget and self.originalLayout is not None:
            layoutManager = slicer.app.layoutManager()
            # Change layout to force reparenting
            layoutManager.layout = slicer.vtkMRMLLayoutNode.SlicerLayoutCustomView
            layoutManager.layout = self.originalLayout
            self.viewerIsUndocked = False
            self.threeDWidget = None
            self.customViewerWidth = None
            self.customViewerHeight = None
            print("3D Viewer docked back to original layout")

    def runScreenCapture(self) -> None:
        if self.resolutionFactor and self.outputPath:
            layoutManager = slicer.app.layoutManager()
            currentLayout = layoutManager.layout
            wasAlreadyUndocked = self.viewerIsUndocked

            # Use the already undocked viewer if available, otherwise undock temporarily
            if self.viewerIsUndocked and self.threeDWidget:
                threeDWidget = self.threeDWidget
                print("Using already undocked 3D viewer")
            else:
                threeDWidget = None
                viewNode = (slicer.mrmlScene.GetNodeByID(self.captureViewNodeID)
                            if self.captureViewNodeID else None)
                if viewNode is not None:
                    threeDWidget = layoutManager.viewWidget(viewNode)
                if threeDWidget is None:
                    threeDWidget = layoutManager.threeDWidget(0)
                threeDWidget.setParent(None)
                threeDWidget.show()

            originalSize = threeDWidget.size
            view = threeDWidget.threeDView()
            viewSize = qt.QSize(view.width, view.height)
            # Hide the view's title bar (pin, view name, buttons) so only the
            # rendered view is captured. Restored in the finally block.
            controller = threeDWidget.threeDController()
            controllerWasVisible = controller.visible
            controller.visible = False
            try:
                # Capture current viewer dimensions (or use pinned size if set)
                if self.pinnedViewerWidth and self.pinnedViewerHeight:
                    threeDWidget.resize(qt.QSize(self.pinnedViewerWidth, self.pinnedViewerHeight))
                    slicer.app.processEvents()
                    captureWidth = self.pinnedViewerWidth
                    captureHeight = self.pinnedViewerHeight
                else:
                    # Without a pinned size, keep the size of the view as the
                    # user sees it (the widget size would include the bar).
                    captureWidth = viewSize.width()
                    captureHeight = viewSize.height()
                    threeDWidget.resize(viewSize)
                    slicer.app.processEvents()
                self.customViewerWidth = captureWidth
                self.customViewerHeight = captureHeight
                print("Capture size:", captureWidth, "x", captureHeight)

                viewNode = threeDWidget.mrmlViewNode()
                originalScaleFactor = viewNode.GetScreenScaleFactor()
                print("Original Screen Scale Factor:", originalScaleFactor)

                # Scale BOTH the widget size AND the screen scale factor for true high-res rendering
                viewNode.SetScreenScaleFactor(originalScaleFactor * self.currentScaleFactor)

                scaledWidth = int(captureWidth * self.currentScaleFactor)
                scaledHeight = int(captureHeight * self.currentScaleFactor)
                threeDWidget.size = qt.QSize(scaledWidth, scaledHeight)
                print("Scaled image size:", scaledWidth, "x", scaledHeight)
                print("Updated Screen Scale Factor:", viewNode.GetScreenScaleFactor())

                if self.removeBackground:
                    # Use the VTK rendering pipeline to capture with a transparent background
                    view = threeDWidget.threeDView()
                    renderWindow = view.renderWindow()

                    # Save state for all renderers
                    renderers = renderWindow.GetRenderers()
                    rendererStates = []
                    renderers.InitTraversal()
                    renderer = renderers.GetNextItem()
                    while renderer:
                        rendererStates.append({
                            'renderer': renderer,
                            'background': renderer.GetBackground(),
                            'background2': renderer.GetBackground2(),
                            'gradientBackground': renderer.GetGradientBackground(),
                            'backgroundAlpha': renderer.GetBackgroundAlpha(),
                        })
                        renderer.SetBackground(0, 0, 0)
                        renderer.SetBackground2(0, 0, 0)
                        renderer.SetGradientBackground(False)
                        renderer.SetBackgroundAlpha(0.0)
                        renderer = renderers.GetNextItem()

                    # Enable alpha bit planes for transparent rendering
                    originalAlphaBitPlanes = renderWindow.GetAlphaBitPlanes()
                    renderWindow.SetAlphaBitPlanes(1)
                    renderWindow.Render()

                    # Capture the view with an RGBA buffer
                    wti = vtk.vtkWindowToImageFilter()
                    wti.SetInput(renderWindow)
                    wti.SetInputBufferTypeToRGBA()
                    wti.ReadFrontBufferOff()
                    wti.Update()

                    writer = vtk.vtkPNGWriter()
                    writer.SetFileName(self.outputPath)
                    writer.SetInputConnection(wti.GetOutputPort())
                    writer.Write()
                    print(f"Transparent screenshot saved to: {self.outputPath}")

                    # Restore all renderer background settings
                    for state in rendererStates:
                        r = state['renderer']
                        r.SetBackground(*state['background'])
                        r.SetBackground2(*state['background2'])
                        r.SetGradientBackground(state['gradientBackground'])
                        r.SetBackgroundAlpha(state['backgroundAlpha'])
                    renderWindow.SetAlphaBitPlanes(originalAlphaBitPlanes)
                    renderWindow.Render()
                else:
                    # Capture the view
                    threeDWidget.grab().save(self.outputPath)
                    print(f"Screenshot saved to: {self.outputPath}")

                # Restore original scale factor and size
                viewNode.SetScreenScaleFactor(originalScaleFactor)
                threeDWidget.size = originalSize
            finally:
                controller.visible = controllerWasVisible

            # Dock the viewer back only if it wasn't already undocked
            if not wasAlreadyUndocked:
                # Close the undocked window and force layout refresh
                threeDWidget.close()
                slicer.app.processEvents()
                # Switch layout to force recreation of the 3D widget
                layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutOneUp3DView)
                slicer.app.processEvents()
                layoutManager.setLayout(currentLayout)
                slicer.app.processEvents()
                self.customViewerWidth = None
                self.customViewerHeight = None
                print("3D Viewer docked back to original layout")
            else:
                # Restore original size even if staying undocked
                threeDWidget.resize(originalSize)
                print("Keeping 3D Viewer undocked as it was before capture")

    #
# HiResScreenCaptureTest
#

# class HiResScreenCaptureTest(ScriptedLoadableModuleTest):
#     """
#     This is the test case for your scripted module.
#     Uses ScriptedLoadableModuleTest base class, available at:
#     https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
#     """
#
#     def setUp(self):
#         """ Do whatever is needed to reset the state - typically a scene clear will be enough.
#         """
#         slicer.mrmlScene.Clear()
#
#     def runTest(self):
#         """Run as few or as many tests as needed here.
#         """
#         self.setUp()
#         self.test_HiResScreenCapture1()
#
#     def test_HiResScreenCapture1(self):
#         """ Ideally you should have several levels of tests.  At the lowest level
#         tests should exercise the functionality of the logic with different inputs
#         (both valid and invalid).  At higher levels your tests should emulate the
#         way the user would interact with your code and confirm that it still works
#         the way you intended.
#         One of the most important features of the tests is that it should alert other
#         developers when their changes will have an impact on the behavior of your
#         module.  For example, if a developer removes a feature that you depend on,
#         your test should break so they know that the feature is needed.
#         """
#
#         self.delayDisplay("Starting the test")
#
#         # Get/create input data
#
#         import SampleData
#         registerSampleData()
#         inputVolume = SampleData.downloadSample('HiResScreenCapture1')
#         self.delayDisplay('Loaded test data set')
#
#         inputScalarRange = inputVolume.GetImageData().GetScalarRange()
#         self.assertEqual(inputScalarRange[0], 0)
#         self.assertEqual(inputScalarRange[1], 695)
#
#         outputVolume = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode")
#         threshold = 100
#
#         # Test the module logic
#
#         logic = HiResScreenCaptureLogic()
#
#         # Test algorithm with non-inverted threshold
#         logic.process(inputVolume, outputVolume, threshold, True)
#         outputScalarRange = outputVolume.GetImageData().GetScalarRange()
#         self.assertEqual(outputScalarRange[0], inputScalarRange[0])
#         self.assertEqual(outputScalarRange[1], threshold)
#
#         # Test algorithm with inverted threshold
#         logic.process(inputVolume, outputVolume, threshold, False)
#         outputScalarRange = outputVolume.GetImageData().GetScalarRange()
#         self.assertEqual(outputScalarRange[0], inputScalarRange[0])
#         self.assertEqual(outputScalarRange[1], inputScalarRange[1])
#
#         self.delayDisplay('Test passed')
